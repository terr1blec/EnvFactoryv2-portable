from pydantic import BaseModel, Field, model_validator
from typing import Dict, List, Optional, Any
import copy
import re

from src.utils.decorator import tool

# ---------------------------------------------------------------------------
# Database Schema
# ---------------------------------------------------------------------------

class Company(BaseModel):
    """A company that uses the corporate travel booking platform."""
    id: str = Field(..., pattern=r"^comp_.+", description="Unique identifier, auto-generated prefix comp_")
    name: str = Field(..., max_length=200, description="Company legal name, max 200 characters")
    default_currency: str = Field(default="USD", description="ISO 4217 currency code (default USD)")
    advance_booking_days: int = Field(default=0, ge=0, le=365, description="Minimum days before departure a booking must be made (0-365)")
    require_approval_above: int = Field(default=0, ge=0, description="Trip total in cents above which manager approval is required")
    created: str = Field(..., description="Timestamp when created")
    metadata: Dict[str, Any] = Field(default={}, description="Arbitrary key-value data (max 20 keys)")

    @model_validator(mode="after")
    def _validate_metadata(self):
        if len(self.metadata) > 20:
            raise ValueError("metadata cannot have more than 20 keys")
        return self


class Traveler(BaseModel):
    """An employee traveler who can make bookings."""
    id: str = Field(..., pattern=r"^trav_.+", description="Unique identifier, prefix trav_")
    company_id: str = Field(..., pattern=r"^comp_.+", description="Foreign key to Company")
    manager_id: Optional[str] = Field(default=None, pattern=r"^trav_.+", description="Foreign key to another Traveler (reporting manager), nullable")
    first_name: str = Field(..., max_length=60, description="Given name, max 60 chars")
    last_name: str = Field(..., max_length=60, description="Surname, max 60 chars")
    email: str = Field(..., max_length=254, description="Work email, max 254 chars")
    phone: str = Field(..., max_length=20, description="Contact phone, max 20 chars")
    department: str = Field(..., max_length=100, description="Department name, max 100 chars")
    cost_center: Optional[str] = Field(default=None, max_length=50, description="Cost center code, max 50 chars, nullable")
    preferred_cabin: str = Field(default="economy", description="Default cabin: economy, premium_economy, business, first")
    loyalty_airline: Optional[str] = Field(default=None, description="IATA airline code, nullable")
    loyalty_number: Optional[str] = Field(default=None, max_length=20, description="Frequent flyer number, max 20 chars, nullable")
    role: str = Field(default="employee", description="Authorization level: employee, manager, admin")
    active: bool = Field(default=True, description="Whether traveler can book")
    created: str = Field(..., description="Timestamp when created")
    metadata: Dict[str, Any] = Field(default={}, description="Arbitrary data, max 20 keys")

    @model_validator(mode="after")
    def _validate_metadata(self):
        if len(self.metadata) > 20:
            raise ValueError("metadata cannot have more than 20 keys")
        if self.role not in ("employee", "manager", "admin"):
            raise ValueError("role must be employee, manager, or admin")
        if self.preferred_cabin not in ("economy", "premium_economy", "business", "first"):
            raise ValueError("preferred_cabin must be economy, premium_economy, business, or first")
        return self


class TravelPolicy(BaseModel):
    """A travel policy that defines booking constraints for a company."""
    id: str = Field(..., pattern=r"^pol_.+", description="Unique identifier, prefix pol_")
    company_id: str = Field(..., pattern=r"^comp_.+", description="Foreign key to Company")
    name: str = Field(..., max_length=120, description="Policy name, max 120 chars")
    applicable_departments: Optional[List[str]] = Field(default=None, description="List of department names it applies to, or null for all")
    max_flight_amount_cents: Optional[int] = Field(default=None, ge=0, description="Maximum cost per flight segment in cents, null = unlimited")
    max_hotel_nightly_cents: Optional[int] = Field(default=None, ge=0, description="Maximum per hotel night in cents, null = unlimited")
    allowed_cabins: List[str] = Field(default=["economy"], description="Allowed cabins: economy, premium_economy, business, first")
    preferred_airlines: Optional[List[str]] = Field(default=None, description="List of IATA codes for preferred airlines, nullable")
    blacklisted_airlines: Optional[List[str]] = Field(default=None, description="List of IATA codes not allowed, nullable")
    advance_days_required: int = Field(default=0, ge=0, le=180, description="Minimum advance booking days (0-180)")
    weekend_stay_required: bool = Field(default=False, description="Whether Saturday night stay is required")
    approval_threshold_cents: int = Field(default=0, ge=0, description="Trip total above which manager approval required (cents)")
    active: bool = Field(default=True, description="Whether policy is enforced")
    created: str = Field(..., description="Timestamp when created")

    @model_validator(mode="after")
    def _validate_cabins(self):
        for c in self.allowed_cabins:
            if c not in ("economy", "premium_economy", "business", "first"):
                raise ValueError(f"Invalid cabin: {c}")
        return self


class FlightSegment(BaseModel):
    """A single flight segment within a booking."""
    id: str = Field(..., pattern=r"^flt_.+", description="Unique identifier, prefix flt_")
    booking_id: Optional[str] = Field(default=None, pattern=r"^bkg_.+", description="Foreign key to Booking, nullable")
    status: str = Field(default="pending", description="pending, confirmed, waitlisted, ticketed, checked_in, boarded, no_show, cancelled, schedule_changed")
    airline: str = Field(..., description="IATA 2-letter airline code")
    flight_number: str = Field(..., description="Flight number (1-4 alphanumeric)")
    departure_iata: str = Field(..., min_length=3, max_length=3, description="3-letter departure airport code")
    arrival_iata: str = Field(..., min_length=3, max_length=3, description="3-letter arrival airport code")
    departure_datetime: str = Field(..., description="Scheduled departure (ISO 8601)")
    arrival_datetime: str = Field(..., description="Scheduled arrival (ISO 8601)")
    fare_class: str = Field(..., description="Booking fare class: J,C,D,I,W,Y,B,M,H,Q,K,L,U,T,E")
    cabin: str = Field(..., description="Travel cabin: economy, premium_economy, business, first")
    fare_name: str = Field(default="STANDARD", description="Branded fare name (e.g., LITE, STANDARD, FLEX)")
    refundable: bool = Field(default=False, description="Whether fare is refundable")
    changeable: bool = Field(default=False, description="Whether changes allowed without penalty")
    base_price_cents: int = Field(..., ge=0, description="Base fare before taxes/fees, in cents")
    tax_fees_cents: int = Field(..., ge=0, description="Taxes and fees, in cents")
    total_price_cents: int = Field(..., ge=0, description="Total price (base + taxes), in cents")
    currency: str = Field(default="USD", description="ISO 4217 currency code")
    last_ticketing_date: Optional[str] = Field(default=None, description="Deadline to ticket before auto-cancel (date, nullable)")
    instant_ticketing_required: bool = Field(default=False, description="Must ticket immediately on booking")
    pnr_reference: Optional[str] = Field(default=None, max_length=6, description="6-char GDS booking reference, nullable")
    ticket_number: Optional[str] = Field(default=None, pattern=r"^\d{13}$", description="13-digit e-ticket number, nullable")
    created: str = Field(..., description="Timestamp when created")
    updated: str = Field(..., description="Timestamp of last modification")

    @model_validator(mode="after")
    def _validate_fields(self):
        valid_statuses = ("pending", "confirmed", "waitlisted", "ticketed", "checked_in", "boarded", "no_show", "cancelled", "schedule_changed")
        if self.status not in valid_statuses:
            raise ValueError(f"Invalid status: {self.status}")
        valid_cabins = ("economy", "premium_economy", "business", "first")
        if self.cabin not in valid_cabins:
            raise ValueError(f"Invalid cabin: {self.cabin}")
        valid_fare_classes = ("J","C","D","I","W","Y","B","M","H","Q","K","L","U","T","E")
        if self.fare_class not in valid_fare_classes:
            raise ValueError(f"Invalid fare class: {self.fare_class}")
        return self


class HotelStay(BaseModel):
    """A hotel stay within a booking."""
    id: str = Field(..., pattern=r"^htl_.+", description="Unique identifier, prefix htl_")
    booking_id: Optional[str] = Field(default=None, pattern=r"^bkg_.+", description="Foreign key to Booking, nullable")
    status: str = Field(default="pending", description="pending, confirmed, cancelled, no_show, checked_in, checked_out")
    hotel_name: str = Field(..., max_length=200, description="Name of the hotel property, max 200 chars")
    hotel_chain_code: str = Field(..., max_length=10, description="GDS chain code (e.g., CY, MR, HI)")
    hotel_property_id: str = Field(..., max_length=20, description="Property ID within chain, max 20 chars")
    check_in_date: str = Field(..., description="Check-in date (YYYY-MM-DD)")
    check_out_date: str = Field(..., description="Check-out date, must be after check-in")
    room_type: str = Field(..., max_length=100, description="Room description, max 100 chars")
    nightly_rate_cents: int = Field(..., ge=0, description="Price per night in cents")
    total_nights: int = Field(..., ge=1, le=30, description="Number of nights (1-30)")
    total_price_cents: int = Field(..., ge=0, description="Total stay cost in cents")
    currency: str = Field(default="USD", description="ISO 4217 currency code")
    confirmation_number: Optional[str] = Field(default=None, max_length=20, description="Hotel provider confirmation code, max 20 chars, nullable")
    cancellation_policy: str = Field(default="Free cancellation 24h before check-in", max_length=500, description="Cancellation/penalty policy text, max 500 chars")
    created: str = Field(..., description="Timestamp when created")
    updated: str = Field(..., description="Timestamp of last modification")

    @model_validator(mode="after")
    def _validate_status(self):
        valid_statuses = ("pending", "confirmed", "cancelled", "no_show", "checked_in", "checked_out")
        if self.status not in valid_statuses:
            raise ValueError(f"Invalid hotel status: {self.status}")
        return self


class ApprovalRequest(BaseModel):
    """An approval request for a booking."""
    id: str = Field(..., pattern=r"^apr_.+", description="Unique identifier, prefix apr_")
    booking_id: str = Field(..., pattern=r"^bkg_.+", description="Foreign key to Booking")
    requester_id: str = Field(..., pattern=r"^trav_.+", description="Foreign key to Traveler (the one requesting)")
    approver_id: Optional[str] = Field(default=None, pattern=r"^trav_.+", description="Foreign key to Traveler assigned to approve, nullable")
    status: str = Field(default="pending", description="pending, approved, rejected, escalated, withdrawn, expired")
    reason: Optional[str] = Field(default=None, max_length=1000, description="Traveler's justification, max 1000 chars, nullable")
    rejection_reason: Optional[str] = Field(default=None, max_length=500, description="Reason for rejection, max 500 chars, nullable")
    escalated_to_id: Optional[str] = Field(default=None, pattern=r"^trav_.+", description="Higher authority Traveler ID, nullable")
    created: str = Field(..., description="Timestamp when created")
    decided_at: Optional[str] = Field(default=None, description="Timestamp when approved/rejected, nullable")
    expires_at: str = Field(..., description="Auto-expiry timestamp (72h from creation)")

    @model_validator(mode="after")
    def _validate_status(self):
        valid_statuses = ("pending", "approved", "rejected", "escalated", "withdrawn", "expired")
        if self.status not in valid_statuses:
            raise ValueError(f"Invalid approval status: {self.status}")
        return self


class Booking(BaseModel):
    """A corporate travel booking containing flight and hotel segments."""
    id: str = Field(..., pattern=r"^bkg_.+", description="Unique identifier, prefix bkg_")
    company_id: str = Field(..., pattern=r"^comp_.+", description="Foreign key to Company")
    traveler_id: str = Field(..., pattern=r"^trav_.+", description="Foreign key to Traveler")
    manager_id: Optional[str] = Field(default=None, pattern=r"^trav_.+", description="Foreign key to approving Traveler, nullable")
    status: str = Field(default="draft", description="draft, pending_approval, approved, booked, in_progress, completed, cancelled, partially_cancelled")
    total_price_cents: int = Field(default=0, ge=0, description="Sum of all segment totals in cents")
    currency: str = Field(default="USD", description="ISO 4217 currency code")
    purpose: str = Field(default="Business trip", max_length=500, description="Trip description, max 500 chars")
    cost_center: Optional[str] = Field(default=None, max_length=50, description="Cost center code, max 50 chars, nullable")
    approval_request_id: Optional[str] = Field(default=None, pattern=r"^apr_.+", description="Foreign key to ApprovalRequest, nullable")
    created: str = Field(..., description="Timestamp when created")
    updated: str = Field(..., description="Timestamp of last modification")
    metadata: Dict[str, Any] = Field(default={}, description="Arbitrary data, max 20 keys")

    @model_validator(mode="after")
    def _validate(self):
        if len(self.metadata) > 20:
            raise ValueError("metadata cannot have more than 20 keys")
        valid_statuses = ("draft", "pending_approval", "approved", "booked", "in_progress", "completed", "cancelled", "partially_cancelled")
        if self.status not in valid_statuses:
            raise ValueError(f"Invalid booking status: {self.status}")
        return self


class CorporateTravelBookingScenario(BaseModel):
    """Top-level scenario model holding the entire corporate travel environment."""
    current_time: str = Field(default="2024-06-01T08:00:00Z", description="Current simulation time (ISO 8601)")
    companies: Dict[str, Company] = Field(default={}, description="Companies keyed by company ID")
    travelers: Dict[str, Traveler] = Field(default={}, description="Travelers keyed by traveler ID")
    travel_policies: Dict[str, TravelPolicy] = Field(default={}, description="Travel policies keyed by policy ID")
    flight_segments: Dict[str, FlightSegment] = Field(default={}, description="Flight segments keyed by segment ID")
    hotel_stays: Dict[str, HotelStay] = Field(default={}, description="Hotel stays keyed by hotel stay ID")
    bookings: Dict[str, Booking] = Field(default={}, description="Bookings keyed by booking ID")
    approval_requests: Dict[str, ApprovalRequest] = Field(default={}, description="Approval requests keyed by request ID")
    # Simulated GDS inventory for searching
    flight_inventory: List[Dict[str, Any]] = Field(default=[], description="Simulated GDS flight inventory for search")
    hotel_inventory: List[Dict[str, Any]] = Field(default=[], description="Simulated GDS hotel inventory for search")
    # Counters for generating IDs
    next_comp: int = Field(default=1, ge=0)
    next_trav: int = Field(default=1, ge=0)
    next_pol: int = Field(default=1, ge=0)
    next_flt: int = Field(default=1, ge=0)
    next_htl: int = Field(default=1, ge=0)
    next_bkg: int = Field(default=1, ge=0)
    next_apr: int = Field(default=1, ge=0)
    next_offer: int = Field(default=1, ge=0)


DATABASE_SCHEMA = [
    Company,
    Traveler,
    TravelPolicy,
    FlightSegment,
    HotelStay,
    ApprovalRequest,
    Booking,
    CorporateTravelBookingScenario,
]


# ---------------------------------------------------------------------------
# Environment Class
# ---------------------------------------------------------------------------

class CorporateTravelBooking:
    """Corporate Travel Booking environment."""

    def __init__(self, config: dict):
        """Initialize the environment; ALL state lives in self.config."""
        self.config = CorporateTravelBookingScenario(**config)
        if not self.config.flight_inventory:
            self._init_flight_inventory()
        if not self.config.hotel_inventory:
            self._init_hotel_inventory()

    # -----------------------------------------------------------------------
    # Internal helpers
    # -----------------------------------------------------------------------

    def _next_id(self, prefix: str) -> str:
        if prefix == "comp_":
            idx = self.config.next_comp
            self.config.next_comp += 1
        elif prefix == "trav_":
            idx = self.config.next_trav
            self.config.next_trav += 1
        elif prefix == "pol_":
            idx = self.config.next_pol
            self.config.next_pol += 1
        elif prefix == "flt_":
            idx = self.config.next_flt
            self.config.next_flt += 1
        elif prefix == "htl_":
            idx = self.config.next_htl
            self.config.next_htl += 1
        elif prefix == "bkg_":
            idx = self.config.next_bkg
            self.config.next_bkg += 1
        elif prefix == "apr_":
            idx = self.config.next_apr
            self.config.next_apr += 1
        elif prefix == "offer_":
            idx = self.config.next_offer
            self.config.next_offer += 1
        else:
            raise ValueError(f"Unknown prefix: {prefix}")
        return f"{prefix}{idx}"

    def _now(self) -> str:
        return self.config.current_time

    def _get_company(self, company_id: str) -> Company:
        if company_id not in self.config.companies:
            raise ValueError(f"Company '{company_id}' not found")
        return self.config.companies[company_id]

    def _get_traveler(self, traveler_id: str) -> Traveler:
        if traveler_id not in self.config.travelers:
            raise ValueError(f"Traveler '{traveler_id}' not found")
        return self.config.travelers[traveler_id]

    def _get_booking(self, booking_id: str) -> Booking:
        if booking_id not in self.config.bookings:
            raise ValueError(f"Booking '{booking_id}' not found")
        return self.config.bookings[booking_id]

    def _get_segment(self, segment_id: str) -> FlightSegment:
        if segment_id not in self.config.flight_segments:
            raise ValueError(f"Flight segment '{segment_id}' not found")
        return self.config.flight_segments[segment_id]

    def _get_hotel_stay(self, stay_id: str) -> HotelStay:
        if stay_id not in self.config.hotel_stays:
            raise ValueError(f"Hotel stay '{stay_id}' not found")
        return self.config.hotel_stays[stay_id]

    def _get_approval_request(self, apr_id: str) -> ApprovalRequest:
        if apr_id not in self.config.approval_requests:
            raise ValueError(f"ApprovalRequest '{apr_id}' not found")
        return self.config.approval_requests[apr_id]

    def _get_applicable_policy(self, company_id: str, traveler: Traveler) -> Optional[TravelPolicy]:
        company_policies = [p for p in self.config.travel_policies.values()
                            if p.company_id == company_id and p.active]
        if not company_policies:
            return None
        for p in company_policies:
            if p.applicable_departments is None:
                return p
            if traveler.department in p.applicable_departments:
                return p
        return company_policies[0]

    def _validate_cabin_allowed(self, cabin: str, policy: Optional[TravelPolicy]):
        if policy and cabin not in policy.allowed_cabins:
            raise ValueError(
                f"Cabin '{cabin}' is not allowed by policy '{policy.id}'. "
                f"Allowed cabins: {policy.allowed_cabins}"
            )

    def _overlapping_active_bookings(self, traveler_id: str) -> int:
        count = 0
        for b in self.config.bookings.values():
            if b.traveler_id == traveler_id and b.status in (
                "draft", "pending_approval", "approved", "booked", "in_progress"
            ):
                count += 1
        return count

    def _booking_segments(self, booking_id: str) -> list:
        flights = [s for s in self.config.flight_segments.values() if s.booking_id == booking_id]
        hotels = [h for h in self.config.hotel_stays.values() if h.booking_id == booking_id]
        return flights + hotels

    def _init_flight_inventory(self):
        inventory = []
        routes = [
            ("AA", "100", "JFK", "LAX", "2024-07-01T07:00:00Z", "2024-07-01T10:30:00Z", "economy", "Y", "ECONOMY", 25000, 5000, False, True, 5),
            ("AA", "100", "JFK", "LAX", "2024-07-01T07:00:00Z", "2024-07-01T10:30:00Z", "business", "J", "BUSINESS", 75000, 12000, True, True, 3),
            ("UA", "200", "JFK", "LAX", "2024-07-01T08:00:00Z", "2024-07-01T11:20:00Z", "economy", "M", "STANDARD", 22000, 4800, False, False, 8),
            ("UA", "200", "JFK", "LAX", "2024-07-01T08:00:00Z", "2024-07-01T11:20:00Z", "premium_economy", "W", "PREMIUM", 45000, 7500, True, True, 4),
            ("DL", "300", "JFK", "LAX", "2024-07-01T09:30:00Z", "2024-07-01T12:50:00Z", "economy", "Q", "LITE", 18000, 4200, False, False, 10),
            ("WN", "400", "LGA", "ORD", "2024-07-01T06:00:00Z", "2024-07-01T07:30:00Z", "economy", "Y", "ECONOMY", 15000, 3000, False, False, 6),
            ("AA", "500", "ORD", "LAX", "2024-07-01T10:00:00Z", "2024-07-01T12:30:00Z", "economy", "Y", "ECONOMY", 20000, 4000, False, True, 7),
            ("UA", "600", "SFO", "JFK", "2024-07-02T06:00:00Z", "2024-07-02T14:30:00Z", "economy", "M", "STANDARD", 23000, 5000, False, False, 9),
            ("DL", "700", "ATL", "LHR", "2024-07-01T18:00:00Z", "2024-07-02T06:30:00Z", "economy", "M", "STANDARD", 60000, 15000, False, False, 5),
            ("DL", "700", "ATL", "LHR", "2024-07-01T18:00:00Z", "2024-07-02T06:30:00Z", "business", "J", "BUSINESS", 180000, 35000, True, True, 2),
            ("BA", "178", "JFK", "LHR", "2024-07-01T21:00:00Z", "2024-07-02T09:00:00Z", "economy", "Y", "ECONOMY", 55000, 14000, False, False, 6),
            ("BA", "178", "JFK", "LHR", "2024-07-01T21:00:00Z", "2024-07-02T09:00:00Z", "business", "J", "CLUB", 200000, 40000, True, True, 4),
            ("BA", "178", "JFK", "LHR", "2024-07-01T21:00:00Z", "2024-07-02T09:00:00Z", "first", "F", "FIRST", 350000, 60000, True, True, 2),
            ("LH", "400", "FRA", "JFK", "2024-07-02T10:00:00Z", "2024-07-02T13:00:00Z", "economy", "Y", "ECONOMY", 50000, 12000, False, False, 7),
            ("LH", "400", "FRA", "JFK", "2024-07-02T10:00:00Z", "2024-07-02T13:00:00Z", "business", "C", "BUSINESS", 160000, 30000, True, True, 3),
            ("EK", "201", "DXB", "JFK", "2024-07-01T02:00:00Z", "2024-07-01T08:30:00Z", "economy", "Y", "ECONOMY", 70000, 18000, False, False, 5),
            ("EK", "201", "DXB", "JFK", "2024-07-01T02:00:00Z", "2024-07-01T08:30:00Z", "first", "F", "FIRST", 400000, 75000, True, True, 1),
            ("AA", "101", "LAX", "JFK", "2024-07-05T07:00:00Z", "2024-07-05T15:30:00Z", "economy", "Y", "ECONOMY", 25000, 5000, False, True, 5),
            ("AA", "101", "LAX", "JFK", "2024-07-05T07:00:00Z", "2024-07-05T15:30:00Z", "business", "J", "BUSINESS", 75000, 12000, True, True, 3),
            ("UA", "201", "LAX", "JFK", "2024-07-05T08:00:00Z", "2024-07-05T16:20:00Z", "economy", "M", "STANDARD", 22000, 4800, False, False, 8),
            ("DL", "301", "LAX", "JFK", "2024-07-05T09:30:00Z", "2024-07-05T17:50:00Z", "economy", "Q", "LITE", 18000, 4200, False, False, 10),
        ]
        for r in routes:
            offer_id = self._next_id("offer_")
            entry = {
                "offer_id": offer_id,
                "airline": r[0],
                "flight_number": r[1],
                "origin_iata": r[2],
                "destination_iata": r[3],
                "departure_datetime": r[4],
                "arrival_datetime": r[5],
                "cabin": r[6],
                "fare_class": r[7],
                "fare_name": r[8],
                "base_price_cents": r[9],
                "tax_fees_cents": r[10],
                "total_price_cents": r[9] + r[10],
                "currency": "USD",
                "refundable": r[11],
                "changeable": r[12],
                "seats_available": r[13],
                "last_ticketing_date": "2024-06-30" if r[9] > 0 else None,
                "instant_ticketing_required": False,
                "departure_date": r[4][:10],
            }
            inventory.append(entry)
        self.config.flight_inventory = inventory

    def _init_hotel_inventory(self):
        inventory = []
        hotels_data = [
            ("Hilton", "HL", "NYC001", "New York", "Standard King", 25000, 3, 75000, "Free cancellation 24h before check-in"),
            ("Hilton", "HL", "NYC001", "New York", "Executive Suite", 45000, 3, 135000, "Free cancellation 48h before check-in"),
            ("Marriott", "MR", "LAX001", "Los Angeles", "Standard Queen", 20000, 2, 40000, "Free cancellation 24h before check-in"),
            ("Marriott", "MR", "LAX001", "Los Angeles", "Junior Suite", 35000, 2, 70000, "Free cancellation 24h before check-in"),
            ("Hyatt", "HY", "CHI001", "Chicago", "Standard Room", 18000, 2, 36000, "Free cancellation 24h before check-in"),
            ("Hyatt", "HY", "CHI001", "Chicago", "Business Suite", 40000, 2, 80000, "Free cancellation 48h before check-in"),
            ("InterContinental", "IH", "LON001", "London", "Standard Double", 30000, 3, 90000, "Free cancellation 24h before check-in"),
            ("InterContinental", "IH", "LON001", "London", "Premium Room", 50000, 3, 150000, "Free cancellation 48h before check-in"),
            ("Four Seasons", "FS", "NYC002", "New York", "Deluxe King", 60000, 2, 120000, "Non-refundable"),
            ("Four Seasons", "FS", "NYC002", "New York", "Premier Suite", 120000, 2, 240000, "Non-refundable"),
        ]
        for h in hotels_data:
            offer_id = self._next_id("offer_")
            entry = {
                "offer_id": offer_id,
                "hotel_name": h[0],
                "hotel_chain_code": h[1],
                "hotel_property_id": h[2],
                "city_iata": h[3],
                "room_type": h[4],
                "nightly_rate_cents": h[5],
                "total_nights": h[6],
                "total_price_cents": h[7],
                "currency": "USD",
                "rooms_available": 5,
                "cancellation_policy": h[8],
            }
            inventory.append(entry)
        self.config.hotel_inventory = inventory

    def _find_flight_offer(self, offer_id: str) -> Optional[dict]:
        for o in self.config.flight_inventory:
            if o["offer_id"] == offer_id:
                return o
        return None

    def _find_hotel_offer(self, offer_id: str) -> Optional[dict]:
        for o in self.config.hotel_inventory:
            if o["offer_id"] == offer_id:
                return o
        return None

    def _check_booking_limits(self, traveler_id: str):
        if self._overlapping_active_bookings(traveler_id) >= 3:
            raise ValueError(
                "Traveler cannot have more than 3 overlapping active bookings."
            )

    def _process_segments(self, company_id: str, traveler_id: str, segments: list):
        """Validate and create segment objects. Returns (flight_ids, hotel_ids, total_price, currency)."""
        company = self._get_company(company_id)
        traveler = self._get_traveler(traveler_id)
        policy = self._get_applicable_policy(company_id, traveler)

        flight_ids = []
        hotel_ids = []
        total_price = 0
        currency = None

        for seg in segments:
            seg_type = seg.get("type")
            offer_id = seg.get("offer_id")
            if not seg_type or not offer_id:
                raise ValueError("Each segment must have 'type' and 'offer_id'")

            if seg_type == "flight":
                offer = self._find_flight_offer(offer_id)
                if not offer:
                    raise ValueError(f"Flight offer '{offer_id}' not found")
                if offer["seats_available"] < 1:
                    raise ValueError(f"Flight offer '{offer_id}' has no seats available")
                self._validate_cabin_allowed(offer["cabin"], policy)
                if policy and policy.blacklisted_airlines:
                    if offer["airline"] in policy.blacklisted_airlines:
                        raise ValueError(f"Airline '{offer['airline']}' is blacklisted by policy")
                if policy and policy.max_flight_amount_cents is not None:
                    if offer["total_price_cents"] > policy.max_flight_amount_cents:
                        raise ValueError(
                            f"Flight total {offer['total_price_cents']} exceeds policy max "
                            f"{policy.max_flight_amount_cents}"
                        )
                seg_currency = offer["currency"]
                if currency is None:
                    currency = seg_currency
                elif currency != seg_currency:
                    raise ValueError("All segments within a single booking must use the same currency")
                total_price += offer["total_price_cents"]

                flt_id = self._next_id("flt_")
                flight_seg = FlightSegment(
                    id=flt_id, status="confirmed",
                    airline=offer["airline"], flight_number=offer["flight_number"],
                    departure_iata=offer["origin_iata"], arrival_iata=offer["destination_iata"],
                    departure_datetime=offer["departure_datetime"], arrival_datetime=offer["arrival_datetime"],
                    fare_class=seg.get("fare_class", offer["fare_class"]),
                    cabin=offer["cabin"], fare_name=offer["fare_name"],
                    refundable=offer["refundable"], changeable=offer["changeable"],
                    base_price_cents=offer["base_price_cents"], tax_fees_cents=offer["tax_fees_cents"],
                    total_price_cents=offer["total_price_cents"], currency=seg_currency,
                    last_ticketing_date=offer.get("last_ticketing_date"),
                    instant_ticketing_required=offer.get("instant_ticketing_required", False),
                    created=self._now(), updated=self._now(),
                )
                self.config.flight_segments[flt_id] = flight_seg
                flight_ids.append(flt_id)

            elif seg_type == "hotel":
                offer = self._find_hotel_offer(offer_id)
                if not offer:
                    raise ValueError(f"Hotel offer '{offer_id}' not found")
                if offer["rooms_available"] < 1:
                    raise ValueError(f"Hotel offer '{offer_id}' has no rooms available")
                if policy and policy.max_hotel_nightly_cents is not None:
                    if offer["nightly_rate_cents"] > policy.max_hotel_nightly_cents:
                        raise ValueError(
                            f"Hotel nightly rate {offer['nightly_rate_cents']} exceeds policy max "
                            f"{policy.max_hotel_nightly_cents}"
                        )
                seg_currency = offer["currency"]
                if currency is None:
                    currency = seg_currency
                elif currency != seg_currency:
                    raise ValueError("All segments within a single booking must use the same currency")
                total_price += offer["total_price_cents"]

                htl_id = self._next_id("htl_")
                hotel_stay = HotelStay(
                    id=htl_id, status="confirmed",
                    hotel_name=offer["hotel_name"], hotel_chain_code=offer["hotel_chain_code"],
                    hotel_property_id=offer["hotel_property_id"],
                    check_in_date=seg.get("check_in_date", ""), check_out_date=seg.get("check_out_date", ""),
                    room_type=offer["room_type"],
                    nightly_rate_cents=offer["nightly_rate_cents"], total_nights=offer["total_nights"],
                    total_price_cents=offer["total_price_cents"], currency=seg_currency,
                    cancellation_policy=offer["cancellation_policy"],
                    created=self._now(), updated=self._now(),
                )
                self.config.hotel_stays[htl_id] = hotel_stay
                hotel_ids.append(htl_id)
            else:
                raise ValueError(f"Unknown segment type: '{seg_type}' (must be 'flight' or 'hotel')")

        return flight_ids, hotel_ids, total_price, currency

    def _create_approval(self, booking_id: str, requester_id: str, approver_id: str, reason: str) -> str:
        """Create an approval request and return its ID."""
        apr_id = self._next_id("apr_")
        from datetime import datetime, timedelta
        try:
            now_dt = datetime.strptime(self._now(), "%Y-%m-%dT%H:%M:%SZ")
            expires_dt = now_dt + timedelta(hours=72)
            expires_at = expires_dt.strftime("%Y-%m-%dT%H:%M:%SZ")
        except ValueError:
            expires_at = "2024-06-04T08:00:00Z"
        approval_req = ApprovalRequest(
            id=apr_id, booking_id=booking_id,
            requester_id=requester_id, approver_id=approver_id,
            status="pending", reason=reason,
            created=self._now(), expires_at=expires_at,
        )
        self.config.approval_requests[apr_id] = approval_req
        return apr_id

    # -----------------------------------------------------------------------
    # Tools
    # -----------------------------------------------------------------------

    @tool
    def search_flights(self, origin_iata: str, destination_iata: str, departure_date: str,
                       return_date: Optional[str] = None, adults: int = 1,
                       cabin: str = "economy", non_stop: bool = False,
                       max_results: int = 10) -> dict:
        """Search simulated GDS inventory for flight offers.

        Args:
            origin_iata: 3-letter departure airport IATA code.
            destination_iata: 3-letter arrival airport IATA code.
            departure_date: Departure date in YYYY-MM-DD format.
            return_date: Return date for round trips (optional).
            adults: Number of adult passengers (1-9).
            cabin: Cabin class: economy, premium_economy, business, first.
            non_stop: If true, only direct flights.
            max_results: Maximum offers to return (max 50).

        Returns:
            Dictionary with 'offers' (list of flight offer dicts) and 'total_count'.
        """
        if adults < 1 or adults > 9:
            raise ValueError("adults must be between 1 and 9")
        if max_results < 1 or max_results > 50:
            raise ValueError("max_results must be between 1 and 50")
        valid_cabins = ("economy", "premium_economy", "business", "first")
        if cabin not in valid_cabins:
            raise ValueError(f"cabin must be one of {valid_cabins}")

        results = []
        for offer in self.config.flight_inventory:
            if offer["origin_iata"] != origin_iata.upper():
                continue
            if offer["destination_iata"] != destination_iata.upper():
                continue
            if offer["departure_date"] != departure_date:
                continue
            if offer["seats_available"] < adults:
                continue
            if offer["cabin"] != cabin:
                continue
            if len(results) >= max_results:
                break
            results.append(dict(offer))

        results.sort(key=lambda x: x["total_price_cents"])
        return {"offers": results[:max_results], "total_count": len(results)}

    @tool
    def search_hotels(self, city_iata: str, check_in_date: str, check_out_date: str,
                      rooms: int = 1, adults: int = 1, max_results: int = 10) -> dict:
        """Search hotel availability by city IATA code and dates.

        Args:
            city_iata: 3-letter city IATA code.
            check_in_date: Check-in date in YYYY-MM-DD.
            check_out_date: Check-out date in YYYY-MM-DD.
            rooms: Number of rooms (1-5).
            adults: Adults per room (1-6).
            max_results: Maximum offers (max 30).

        Returns:
            Dictionary with 'offers' (list of hotel offer dicts) and 'total_count'.
        """
        if rooms < 1 or rooms > 5:
            raise ValueError("rooms must be between 1 and 5")
        if adults < 1 or adults > 6:
            raise ValueError("adults must be between 1 and 6")
        if max_results < 1 or max_results > 30:
            raise ValueError("max_results must be between 1 and 30")

        from datetime import datetime
        try:
            cin = datetime.strptime(check_in_date, "%Y-%m-%d").date()
            cout = datetime.strptime(check_out_date, "%Y-%m-%d").date()
        except ValueError:
            raise ValueError("Dates must be in YYYY-MM-DD format")
        if cout <= cin:
            raise ValueError("check_out_date must be after check_in_date")
        total_nights = (cout - cin).days

        results = []
        for offer in self.config.hotel_inventory:
            if offer["city_iata"] != city_iata:
                continue
            if offer["rooms_available"] < rooms:
                continue
            if offer["total_nights"] != total_nights:
                continue
            if len(results) >= max_results:
                break
            results.append(dict(offer))

        results.sort(key=lambda x: x["total_price_cents"])
        return {"offers": results[:max_results], "total_count": len(results)}

    @tool
    def create_booking(self, company_id: str, traveler_id: str, segments: list,
                       purpose: str = "Business trip",
                       cost_center: Optional[str] = None) -> dict:
        """Create a booking for a traveler with given segments.

        Validates company, traveler, policy rules, inventory, and approval
        threshold. If approval needed, sets pending_approval and creates an
        ApprovalRequest.

        Args:
            company_id: ID of the company owning the booking.
            traveler_id: ID of the traveler making the booking.
            segments: List of segment dicts, each with type (flight/hotel) and
                      offer_id. Optional fare_class for flights.
            purpose: Trip description.
            cost_center: Cost center code.

        Returns:
            Dictionary with booking details including id, status, segments, etc.
        """
        company = self._get_company(company_id)
        traveler = self._get_traveler(traveler_id)
        if traveler.company_id != company_id:
            raise ValueError("Traveler does not belong to this company")
        if not traveler.active:
            raise ValueError("Traveler is not active and cannot make bookings")
        if not segments or len(segments) == 0:
            raise ValueError("At least one segment is required")
        if len(segments) > 8:
            raise ValueError("A booking cannot have more than 8 segments")

        self._check_booking_limits(traveler_id)
        policy = self._get_applicable_policy(company_id, traveler)
        flight_ids, hotel_ids, total_price, currency = self._process_segments(
            company_id, traveler_id, segments
        )

        # Determine if approval is needed
        approval_threshold = company.require_approval_above
        if policy and policy.approval_threshold_cents > 0:
            approval_threshold = max(approval_threshold, policy.approval_threshold_cents)

        needs_approval = total_price > approval_threshold
        booking_status = "draft"
        approval_request_id = None

        if needs_approval:
            manager_id = traveler.manager_id
            if not manager_id:
                raise ValueError("Approval is required but traveler has no assigned manager")
            booking_status = "pending_approval"

        # Create booking first
        bkg_id = self._next_id("bkg_")
        booking = Booking(
            id=bkg_id, company_id=company_id, traveler_id=traveler_id,
            manager_id=traveler.manager_id, status=booking_status,
            total_price_cents=total_price, currency=currency or "USD",
            purpose=purpose, cost_center=cost_center,
            created=self._now(), updated=self._now(),
        )
        self.config.bookings[bkg_id] = booking

        # Link segments to booking
        for flt_id in flight_ids:
            self.config.flight_segments[flt_id].booking_id = bkg_id
        for htl_id in hotel_ids:
            self.config.hotel_stays[htl_id].booking_id = bkg_id

        # Create approval request now that booking exists
        if needs_approval:
            apr_id = self._create_approval(bkg_id, traveler_id, traveler.manager_id, purpose)
            approval_request_id = apr_id
            booking.approval_request_id = apr_id

        if not needs_approval:
            booking.status = "booked"

        return self.retrieve_booking(booking_id=bkg_id)

    @tool
    def create_booking_with_approval(self, company_id: str, traveler_id: str,
                                      segments: list,
                                      purpose: str = "Business trip",
                                      cost_center: Optional[str] = None,
                                      approval_override: bool = False) -> dict:
        """Create a booking with optional approval override.

        Same as create_booking but can force creation of an ApprovalRequest
        even if the booking total is below the approval threshold.

        Args:
            company_id: ID of the company.
            traveler_id: ID of the traveler.
            segments: List of segment dicts with type and offer_id.
            purpose: Trip description.
            cost_center: Cost center code.
            approval_override: If true, forces pending_approval regardless of amount.

        Returns:
            Dictionary with booking details.
        """
        company = self._get_company(company_id)
        traveler = self._get_traveler(traveler_id)
        if traveler.company_id != company_id:
            raise ValueError("Traveler does not belong to this company")
        if not traveler.active:
            raise ValueError("Traveler is not active and cannot make bookings")
        if not segments or len(segments) == 0:
            raise ValueError("At least one segment is required")
        if len(segments) > 8:
            raise ValueError("A booking cannot have more than 8 segments")

        self._check_booking_limits(traveler_id)
        policy = self._get_applicable_policy(company_id, traveler)
        flight_ids, hotel_ids, total_price, currency = self._process_segments(
            company_id, traveler_id, segments
        )

        approval_threshold = company.require_approval_above
        if policy and policy.approval_threshold_cents > 0:
            approval_threshold = max(approval_threshold, policy.approval_threshold_cents)

        needs_approval = approval_override or (total_price > approval_threshold)
        booking_status = "draft"
        approval_request_id = None

        if needs_approval:
            manager_id = traveler.manager_id
            if not manager_id:
                raise ValueError("Approval is required but traveler has no assigned manager")
            booking_status = "pending_approval"

        bkg_id = self._next_id("bkg_")
        booking = Booking(
            id=bkg_id, company_id=company_id, traveler_id=traveler_id,
            manager_id=traveler.manager_id, status=booking_status,
            total_price_cents=total_price, currency=currency or "USD",
            purpose=purpose, cost_center=cost_center,
            created=self._now(), updated=self._now(),
        )
        self.config.bookings[bkg_id] = booking

        for flt_id in flight_ids:
            self.config.flight_segments[flt_id].booking_id = bkg_id
        for htl_id in hotel_ids:
            self.config.hotel_stays[htl_id].booking_id = bkg_id

        if needs_approval:
            apr_id = self._create_approval(bkg_id, traveler_id, traveler.manager_id, purpose)
            approval_request_id = apr_id
            booking.approval_request_id = apr_id

        if not needs_approval:
            booking.status = "booked"

        return self.retrieve_booking(booking_id=bkg_id)

    @tool
    def approve_booking(self, approval_request_id: str, decision: str,
                        rejection_reason: Optional[str] = None,
                        escalate: bool = False) -> dict:
        """Act on an approval request: approve, reject, or escalate.

        On approval, the booking transitions to booked; on rejection the
        booking returns to draft; escalation sends to higher manager.

        Args:
            approval_request_id: ID of the approval request.
            decision: 'approved' or 'rejected'.
            rejection_reason: Required if decision is rejected.
            escalate: If true and decision is rejected, escalate to higher manager.

        Returns:
            Dictionary with updated booking and approval info.
        """
        apr = self._get_approval_request(approval_request_id)
        if apr.status != "pending":
            raise ValueError(f"Approval request is already {apr.status}")
        if decision not in ("approved", "rejected"):
            raise ValueError("decision must be 'approved' or 'rejected'")
        if decision == "rejected" and not rejection_reason:
            raise ValueError("rejection_reason is required when rejecting")

        booking = self._get_booking(apr.booking_id)

        if decision == "approved":
            approver = self._get_traveler(apr.approver_id)
            if approver.id == booking.traveler_id:
                raise ValueError("A manager cannot approve a booking where they are the traveler")
            apr.status = "approved"
            apr.decided_at = self._now()
            booking.status = "booked"
            booking.updated = self._now()
        else:
            apr.status = "rejected"
            apr.decided_at = self._now()
            apr.rejection_reason = rejection_reason
            if escalate:
                approver = self._get_traveler(apr.approver_id)
                if not approver.manager_id:
                    raise ValueError("No higher manager to escalate to")
                new_apr_id = self._create_approval(
                    booking.id, apr.requester_id, approver.manager_id, apr.reason or ""
                )
                booking.approval_request_id = new_apr_id
                booking.updated = self._now()
                apr.escalated_to_id = approver.manager_id
                apr.status = "escalated"
            else:
                booking.status = "draft"
                booking.updated = self._now()

        return {
            "approval_request": apr.model_dump(),
            "booking": booking.model_dump(),
        }

    @tool
    def cancel_booking(self, booking_id: str, segment_ids: Optional[list] = None,
                       reason: str = "traveller_request") -> dict:
        """Cancel an entire booking or specific segments.

        Applies cancellation fees based on fare rules (refundable vs
        nonrefundable) and remaining time to departure.

        Args:
            booking_id: ID of the booking to cancel.
            segment_ids: List of segment IDs to cancel (null = cancel all).
            reason: Reason code: traveller_request, schedule_change, policy_violation.

        Returns:
            Dictionary with updated booking and cancellation summary.
        """
        if reason not in ("traveller_request", "schedule_change", "policy_violation"):
            raise ValueError("reason must be traveller_request, schedule_change, or policy_violation")

        booking = self._get_booking(booking_id)
        if booking.status in ("cancelled", "completed"):
            raise ValueError(f"Booking is already {booking.status}")

        all_flights = {s.id: s for s in self.config.flight_segments.values()
                       if s.booking_id == booking_id}
        all_hotels = {h.id: h for h in self.config.hotel_stays.values()
                      if h.booking_id == booking_id}

        cancellation_summary = {
            "refund_cents": 0,
            "penalty_cents": 0,
            "cancelled_segments": [],
        }

        if segment_ids is None:
            target_segments = list(all_flights.keys()) + list(all_hotels.keys())
        else:
            target_segments = segment_ids

        for seg_id in target_segments:
            if seg_id in all_flights:
                seg = all_flights[seg_id]
                if seg.status == "cancelled":
                    continue
                refund = 0
                penalty = 0
                if reason == "schedule_change":
                    refund = seg.total_price_cents
                elif seg.refundable:
                    refund = seg.total_price_cents
                    if reason == "traveller_request":
                        penalty = min(5000, int(seg.total_price_cents * 0.05))
                        refund = max(0, refund - penalty)
                else:
                    from datetime import datetime
                    try:
                        created_dt = datetime.strptime(seg.created, "%Y-%m-%dT%H:%M:%SZ")
                        dep_dt = datetime.strptime(seg.departure_datetime, "%Y-%m-%dT%H:%M:%SZ")
                        now_dt = datetime.strptime(self._now(), "%Y-%m-%dT%H:%M:%SZ")
                        days_to_departure = (dep_dt - created_dt).days
                        hours_since_creation = (now_dt - created_dt).total_seconds() / 3600
                        if days_to_departure > 7 and hours_since_creation <= 24:
                            refund = seg.total_price_cents
                        else:
                            penalty = seg.total_price_cents
                    except ValueError:
                        penalty = seg.total_price_cents

                seg.status = "cancelled"
                seg.updated = self._now()
                cancellation_summary["refund_cents"] += refund
                cancellation_summary["penalty_cents"] += penalty
                cancellation_summary["cancelled_segments"].append({
                    "segment_id": seg_id, "type": "flight",
                    "refund_cents": refund, "penalty_cents": penalty,
                })

            elif seg_id in all_hotels:
                stay = all_hotels[seg_id]
                if stay.status == "cancelled":
                    continue
                refund = 0
                penalty = 0
                if "Non-refundable" in stay.cancellation_policy:
                    penalty = stay.total_price_cents
                elif "48h" in stay.cancellation_policy or "48 hours" in stay.cancellation_policy.lower():
                    penalty = int(stay.total_price_cents * 0.2)
                    refund = stay.total_price_cents - penalty
                else:
                    refund = stay.total_price_cents

                stay.status = "cancelled"
                stay.updated = self._now()
                cancellation_summary["refund_cents"] += refund
                cancellation_summary["penalty_cents"] += penalty
                cancellation_summary["cancelled_segments"].append({
                    "segment_id": seg_id, "type": "hotel",
                    "refund_cents": refund, "penalty_cents": penalty,
                })
            else:
                raise ValueError(f"Segment '{seg_id}' not found in booking '{booking_id}'")

        remaining = self._booking_segments(booking_id)
        remaining_active = [s for s in remaining if
                           (isinstance(s, FlightSegment) and s.status != "cancelled") or
                           (isinstance(s, HotelStay) and s.status != "cancelled")]
        if len(remaining_active) == 0:
            booking.status = "cancelled"
        else:
            booking.status = "partially_cancelled"
        booking.updated = self._now()

        return {"booking": booking.model_dump(), "cancellation_summary": cancellation_summary}

    @tool
    def change_flight(self, segment_id: str, new_offer_id: str,
                      reason: Optional[str] = None) -> dict:
        """Change a flight segment to a new flight offer.

        Validates the new offer has the same origin/destination, cabin is same
        or higher, and fare rules. Computes fare difference and applies change
        fees if any.

        Args:
            segment_id: ID of the flight segment to change.
            new_offer_id: ID of the new flight offer from search.
            reason: Reason for change.

        Returns:
            Dictionary with updated booking containing old segment cancelled
            and new segment added.
        """
        seg = self._get_segment(segment_id)
        if seg.status == "cancelled":
            raise ValueError("Cannot change a cancelled segment")

        booking = self._get_booking(seg.booking_id)
        offer = self._find_flight_offer(new_offer_id)
        if not offer:
            raise ValueError(f"New flight offer '{new_offer_id}' not found")

        if offer["origin_iata"] != seg.departure_iata:
            raise ValueError("New flight must have the same origin airport")
        if offer["destination_iata"] != seg.arrival_iata:
            raise ValueError("New flight must have the same destination airport")

        cabin_ranks = {"economy": 0, "premium_economy": 1, "business": 2, "first": 3}
        if cabin_ranks[offer["cabin"]] < cabin_ranks[seg.cabin]:
            raise ValueError(
                "New cabin class must be the same or higher than the original. "
                f"Original: {seg.cabin}, New: {offer['cabin']}"
            )

        if offer["seats_available"] < 1:
            raise ValueError("New flight offer has no seats available")

        fare_diff = offer["total_price_cents"] - seg.total_price_cents
        change_fee = 0
        if not seg.changeable:
            change_fee = int(seg.total_price_cents * 0.3)
        total_charge = max(0, fare_diff) + change_fee

        old_seg = self.config.flight_segments[segment_id]
        old_seg.status = "cancelled"
        old_seg.updated = self._now()

        flt_id = self._next_id("flt_")
        new_seg = FlightSegment(
            id=flt_id, booking_id=booking.id, status="confirmed",
            airline=offer["airline"], flight_number=offer["flight_number"],
            departure_iata=offer["origin_iata"], arrival_iata=offer["destination_iata"],
            departure_datetime=offer["departure_datetime"], arrival_datetime=offer["arrival_datetime"],
            fare_class=offer["fare_class"], cabin=offer["cabin"],
            fare_name=offer["fare_name"],
            refundable=offer["refundable"], changeable=offer["changeable"],
            base_price_cents=offer["base_price_cents"], tax_fees_cents=offer["tax_fees_cents"],
            total_price_cents=offer["total_price_cents"], currency=offer["currency"],
            last_ticketing_date=offer.get("last_ticketing_date"),
            instant_ticketing_required=offer.get("instant_ticketing_required", False),
            created=self._now(), updated=self._now(),
        )
        self.config.flight_segments[flt_id] = new_seg

        booking.total_price_cents = (
            booking.total_price_cents - seg.total_price_cents + offer["total_price_cents"]
        )
        booking.updated = self._now()

        return {
            "booking": booking.model_dump(),
            "old_segment": old_seg.model_dump(),
            "new_segment": new_seg.model_dump(),
            "fare_difference_cents": fare_diff,
            "change_fee_cents": change_fee,
            "total_charge_cents": total_charge,
        }

    @tool
    def retrieve_booking(self, booking_id: str) -> dict:
        """Retrieve a full booking object with all associated segments.

        Args:
            booking_id: ID of the booking.

        Returns:
            Dictionary with booking, flight_segments, hotel_stays, and
            approval_request if applicable.
        """
        booking = self._get_booking(booking_id)
        flights = [s.model_dump() for s in self.config.flight_segments.values()
                   if s.booking_id == booking_id]
        hotels = [h.model_dump() for h in self.config.hotel_stays.values()
                  if h.booking_id == booking_id]
        apr = None
        if booking.approval_request_id:
            apr_obj = self.config.approval_requests.get(booking.approval_request_id)
            if apr_obj:
                apr = apr_obj.model_dump()
        return {
            "booking": booking.model_dump(),
            "flight_segments": flights,
            "hotel_stays": hotels,
            "approval_request": apr,
        }

    @tool
    def list_bookings(self, company_id: Optional[str] = None,
                      traveler_id: Optional[str] = None,
                      status: Optional[str] = None,
                      date_from: Optional[str] = None,
                      date_to: Optional[str] = None,
                      limit: int = 20, offset: int = 0) -> dict:
        """List bookings with filters and pagination.

        Args:
            company_id: Filter by company ID.
            traveler_id: Filter by traveler ID.
            status: Filter by booking status.
            date_from: Earliest departure date (YYYY-MM-DD).
            date_to: Latest departure date (YYYY-MM-DD).
            limit: Max results (max 100).
            offset: Pagination offset.

        Returns:
            Dictionary with 'bookings' list and 'total_count'.
        """
        if limit < 1 or limit > 100:
            raise ValueError("limit must be between 1 and 100")
        if offset < 0:
            raise ValueError("offset must be non-negative")

        results = []
        for b in self.config.bookings.values():
            if company_id and b.company_id != company_id:
                continue
            if traveler_id and b.traveler_id != traveler_id:
                continue
            if status and b.status != status:
                continue
            if date_from or date_to:
                segs = self._booking_segments(b.id)
                seg_dates = []
                for s in segs:
                    if isinstance(s, FlightSegment) and s.departure_datetime:
                        seg_dates.append(s.departure_datetime[:10])
                if seg_dates:
                    earliest = min(seg_dates)
                    if date_from and earliest < date_from:
                        continue
                    if date_to and earliest > date_to:
                        continue
            results.append(b)

        results.sort(key=lambda x: x.created, reverse=True)
        total = len(results)
        paginated = results[offset:offset + limit]

        return {
            "bookings": [b.model_dump() for b in paginated],
            "total_count": total,
            "limit": limit,
            "offset": offset,
        }

    @tool
    def manage_traveler(self, traveler_id: str,
                        first_name: Optional[str] = None,
                        last_name: Optional[str] = None,
                        email: Optional[str] = None,
                        phone: Optional[str] = None,
                        department: Optional[str] = None,
                        cost_center: Optional[str] = None,
                        preferred_cabin: Optional[str] = None,
                        loyalty_airline: Optional[str] = None,
                        loyalty_number: Optional[str] = None,
                        manager_id: Optional[str] = None,
                        active: Optional[bool] = None) -> dict:
        """Update traveler fields.

        If deactivating, fails if traveler has active bookings.

        Args:
            traveler_id: ID of traveler to update.
            first_name: New first name.
            last_name: New last name.
            email: New email.
            phone: New phone.
            department: New department.
            cost_center: New cost center.
            preferred_cabin: New cabin preference.
            loyalty_airline: New loyalty airline IATA code.
            loyalty_number: New loyalty number.
            manager_id: New manager ID.
            active: Set active/inactive.

        Returns:
            Dictionary with updated traveler data.
        """
        traveler = self._get_traveler(traveler_id)
        if active is False:
            active_count = self._overlapping_active_bookings(traveler_id)
            if active_count > 0:
                raise ValueError(
                    f"Cannot deactivate traveler with {active_count} active booking(s)"
                )

        if first_name is not None:
            traveler.first_name = first_name
        if last_name is not None:
            traveler.last_name = last_name
        if email is not None:
            traveler.email = email
        if phone is not None:
            traveler.phone = phone
        if department is not None:
            traveler.department = department
        if cost_center is not None:
            traveler.cost_center = cost_center
        if preferred_cabin is not None:
            if preferred_cabin not in ("economy", "premium_economy", "business", "first"):
                raise ValueError("preferred_cabin must be economy, premium_economy, business, or first")
            traveler.preferred_cabin = preferred_cabin
        if loyalty_airline is not None:
            traveler.loyalty_airline = loyalty_airline
        if loyalty_number is not None:
            traveler.loyalty_number = loyalty_number
        if manager_id is not None:
            self._get_traveler(manager_id)
            traveler.manager_id = manager_id
        if active is not None:
            traveler.active = active

        return {"traveler": traveler.model_dump()}

    @tool
    def create_traveler(self, company_id: str, first_name: str, last_name: str,
                        email: str, phone: str, department: str,
                        cost_center: Optional[str] = None,
                        preferred_cabin: str = "economy",
                        manager_id: Optional[str] = None,
                        role: str = "employee") -> dict:
        """Create a new traveler for a company.

        Args:
            company_id: ID of the company.
            first_name: Given name.
            last_name: Surname.
            email: Work email.
            phone: Contact phone.
            department: Department name.
            cost_center: Cost center code.
            preferred_cabin: Default cabin.
            manager_id: Reporting manager's traveler ID.
            role: employee, manager, or admin.

        Returns:
            Dictionary with created traveler data.
        """
        self._get_company(company_id)
        if role not in ("employee", "manager", "admin"):
            raise ValueError("role must be employee, manager, or admin")
        if preferred_cabin not in ("economy", "premium_economy", "business", "first"):
            raise ValueError("preferred_cabin must be economy, premium_economy, business, or first")
        if manager_id:
            self._get_traveler(manager_id)

        trav_id = self._next_id("trav_")
        traveler = Traveler(
            id=trav_id, company_id=company_id, manager_id=manager_id,
            first_name=first_name, last_name=last_name, email=email,
            phone=phone, department=department, cost_center=cost_center,
            preferred_cabin=preferred_cabin, role=role, active=True,
            created=self._now(),
        )
        self.config.travelers[trav_id] = traveler
        return {"traveler": traveler.model_dump()}

    @tool
    def update_travel_policy(self, policy_id: str,
                             name: Optional[str] = None,
                             max_flight_amount_cents: Optional[int] = None,
                             max_hotel_nightly_cents: Optional[int] = None,
                             allowed_cabins: Optional[list] = None,
                             preferred_airlines: Optional[list] = None,
                             blacklisted_airlines: Optional[list] = None,
                             advance_days_required: Optional[int] = None,
                             weekend_stay_required: Optional[bool] = None,
                             approval_threshold_cents: Optional[int] = None,
                             active: Optional[bool] = None) -> dict:
        """Update an existing travel policy.

        Changes apply to new bookings only; existing bookings are grandfathered.

        Args:
            policy_id: ID of the policy to update.
            name: New policy name.
            max_flight_amount_cents: New max flight cost.
            max_hotel_nightly_cents: New max hotel nightly cost.
            allowed_cabins: New allowed cabins list.
            preferred_airlines: New preferred airline list.
            blacklisted_airlines: New blacklisted airline list.
            advance_days_required: New minimum advance days.
            weekend_stay_required: Whether Saturday night stay required.
            approval_threshold_cents: New approval threshold.
            active: Whether policy is active.

        Returns:
            Dictionary with updated policy.
        """
        if policy_id not in self.config.travel_policies:
            raise ValueError(f"Travel policy '{policy_id}' not found")

        policy = self.config.travel_policies[policy_id]
        if name is not None:
            policy.name = name
        if max_flight_amount_cents is not None:
            policy.max_flight_amount_cents = max_flight_amount_cents
        if max_hotel_nightly_cents is not None:
            policy.max_hotel_nightly_cents = max_hotel_nightly_cents
        if allowed_cabins is not None:
            for c in allowed_cabins:
                if c not in ("economy", "premium_economy", "business", "first"):
                    raise ValueError(f"Invalid cabin: {c}")
            policy.allowed_cabins = allowed_cabins
        if preferred_airlines is not None:
            policy.preferred_airlines = preferred_airlines
        if blacklisted_airlines is not None:
            policy.blacklisted_airlines = blacklisted_airlines
        if advance_days_required is not None:
            if advance_days_required < 0 or advance_days_required > 180:
                raise ValueError("advance_days_required must be between 0 and 180")
            policy.advance_days_required = advance_days_required
        if weekend_stay_required is not None:
            policy.weekend_stay_required = weekend_stay_required
        if approval_threshold_cents is not None:
            policy.approval_threshold_cents = approval_threshold_cents
        if active is not None:
            policy.active = active

        return {"travel_policy": policy.model_dump()}

    @tool
    def get_travel_policy(self, policy_id: Optional[str] = None,
                          company_id: Optional[str] = None) -> dict:
        """Retrieve a travel policy by ID or the applicable policy for a company.

        Args:
            policy_id: Policy ID to retrieve.
            company_id: Company ID to get the applicable policy.

        Returns:
            Dictionary with travel_policy data.
        """
        if policy_id:
            if policy_id not in self.config.travel_policies:
                raise ValueError(f"Travel policy '{policy_id}' not found")
            return {"travel_policy": self.config.travel_policies[policy_id].model_dump()}
        elif company_id:
            self._get_company(company_id)
            company_policies = [p for p in self.config.travel_policies.values()
                                if p.company_id == company_id and p.active]
            if not company_policies:
                return {"travel_policy": None}
            return {"travel_policy": company_policies[0].model_dump()}
        else:
            raise ValueError("Either policy_id or company_id must be provided")

    @tool
    def ticket_segment(self, segment_id: str) -> dict:
        """Issue an e-ticket for a confirmed flight segment.

        Generates a 13-digit ticket number and sets status to ticketed.

        Args:
            segment_id: ID of the flight segment to ticket.

        Returns:
            Dictionary with updated segment data.
        """
        seg = self._get_segment(segment_id)
        if seg.status != "confirmed":
            raise ValueError(f"Cannot ticket segment with status '{seg.status}'")

        import random
        ticket_num = f"{random.randint(1000000000000, 9999999999999)}"
        seg.ticket_number = ticket_num
        seg.status = "ticketed"
        seg.updated = self._now()

        return {"flight_segment": seg.model_dump()}


TOOL_CLASS = CorporateTravelBooking
