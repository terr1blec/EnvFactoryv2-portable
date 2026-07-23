"""
CorporateTravelBooking — A simulated corporate travel management platform.
Allows companies to manage employee profiles, define travel policies, search
for flights and hotel rooms from a GDS-like inventory, book them, manage
approvals, and handle post-booking changes and cancellations.
"""

from __future__ import annotations

import math
import re
from datetime import datetime, timedelta, date, timezone
from typing import Dict, List, Optional, Any, Union

from pydantic import BaseModel, Field, model_validator, field_validator
from src.utils.decorator import tool

# ---------------------------------------------------------------------------
# Constants — Reference Data
# ---------------------------------------------------------------------------

AIRPORTS: Dict[str, dict] = {
    "JFK": {"name": "John F Kennedy International", "city": "New York", "country": "US", "timezone": "America/New_York"},
    "LHR": {"name": "London Heathrow", "city": "London", "country": "GB", "timezone": "Europe/London"},
    "CDG": {"name": "Charles de Gaulle", "city": "Paris", "country": "FR", "timezone": "Europe/Paris"},
    "NRT": {"name": "Narita International", "city": "Tokyo", "country": "JP", "timezone": "Asia/Tokyo"},
    "SIN": {"name": "Changi International", "city": "Singapore", "country": "SG", "timezone": "Asia/Singapore"},
    "DXB": {"name": "Dubai International", "city": "Dubai", "country": "AE", "timezone": "Asia/Dubai"},
    "HKG": {"name": "Hong Kong International", "city": "Hong Kong", "country": "HK", "timezone": "Asia/Hong_Kong"},
    "FRA": {"name": "Frankfurt International", "city": "Frankfurt", "country": "DE", "timezone": "Europe/Berlin"},
    "SFO": {"name": "San Francisco International", "city": "San Francisco", "country": "US", "timezone": "America/Los_Angeles"},
    "ORD": {"name": "Chicago O'Hare", "city": "Chicago", "country": "US", "timezone": "America/Chicago"},
    "AMS": {"name": "Amsterdam Schiphol", "city": "Amsterdam", "country": "NL", "timezone": "Europe/Amsterdam"},
    "SYD": {"name": "Sydney Kingsford Smith", "city": "Sydney", "country": "AU", "timezone": "Australia/Sydney"},
    "ICN": {"name": "Incheon International", "city": "Seoul", "country": "KR", "timezone": "Asia/Seoul"},
    "DEL": {"name": "Indira Gandhi International", "city": "Delhi", "country": "IN", "timezone": "Asia/Kolkata"},
    "BKK": {"name": "Suvarnabhumi", "city": "Bangkok", "country": "TH", "timezone": "Asia/Bangkok"},
    "PEK": {"name": "Beijing Capital", "city": "Beijing", "country": "CN", "timezone": "Asia/Shanghai"},
    "MUC": {"name": "Munich International", "city": "Munich", "country": "DE", "timezone": "Europe/Berlin"},
    "MAD": {"name": "Madrid Barajas", "city": "Madrid", "country": "ES", "timezone": "Europe/Madrid"},
    "FCO": {"name": "Leonardo da Vinci–Fiumicino", "city": "Rome", "country": "IT", "timezone": "Europe/Rome"},
    "LAX": {"name": "Los Angeles International", "city": "Los Angeles", "country": "US", "timezone": "America/Los_Angeles"},
}

AIRLINES: Dict[str, dict] = {
    "AA": {"icao": "AAL", "name": "American Airlines", "country": "US", "alliance": "oneworld"},
    "UA": {"icao": "UAL", "name": "United Airlines", "country": "US", "alliance": "Star Alliance"},
    "DL": {"icao": "DAL", "name": "Delta Air Lines", "country": "US", "alliance": "SkyTeam"},
    "BA": {"icao": "BAW", "name": "British Airways", "country": "GB", "alliance": "oneworld"},
    "LH": {"icao": "DLH", "name": "Lufthansa", "country": "DE", "alliance": "Star Alliance"},
    "AF": {"icao": "AFR", "name": "Air France", "country": "FR", "alliance": "SkyTeam"},
    "SQ": {"icao": "SIA", "name": "Singapore Airlines", "country": "SG", "alliance": "Star Alliance"},
    "EK": {"icao": "UAE", "name": "Emirates", "country": "AE", "alliance": "None"},
    "QR": {"icao": "QTR", "name": "Qatar Airways", "country": "QA", "alliance": "oneworld"},
    "CX": {"icao": "CPA", "name": "Cathay Pacific", "country": "HK", "alliance": "oneworld"},
    "JL": {"icao": "JAL", "name": "Japan Airlines", "country": "JP", "alliance": "oneworld"},
    "KE": {"icao": "KAL", "name": "Korean Air", "country": "KR", "alliance": "SkyTeam"},
    "NH": {"icao": "ANA", "name": "All Nippon Airways", "country": "JP", "alliance": "Star Alliance"},
    "IB": {"icao": "IBE", "name": "Iberia", "country": "ES", "alliance": "oneworld"},
    "AZ": {"icao": "AZA", "name": "ITA Airways", "country": "IT", "alliance": "SkyTeam"},
    "TK": {"icao": "THY", "name": "Turkish Airlines", "country": "TR", "alliance": "Star Alliance"},
    "KL": {"icao": "KLM", "name": "KLM Royal Dutch Airlines", "country": "NL", "alliance": "SkyTeam"},
    "AY": {"icao": "FIN", "name": "Finnair", "country": "FI", "alliance": "oneworld"},
    "VS": {"icao": "VIR", "name": "Virgin Atlantic", "country": "GB", "alliance": "SkyTeam"},
    "AC": {"icao": "ACA", "name": "Air Canada", "country": "CA", "alliance": "Star Alliance"},
}

HOTEL_CHAINS: Dict[str, dict] = {
    "CY": {"brand": "Courtyard by Marriott", "parent": "Marriott", "scale": "Midscale"},
    "MR": {"brand": "Marriott Hotels", "parent": "Marriott", "scale": "Upper Upscale"},
    "HI": {"brand": "Hilton Hotels", "parent": "Hilton", "scale": "Upscale"},
    "HH": {"brand": "Hampton by Hilton", "parent": "Hilton", "scale": "Upper Midscale"},
    "IC": {"brand": "InterContinental", "parent": "IHG", "scale": "Luxury"},
    "CP": {"brand": "Holiday Inn", "parent": "IHG", "scale": "Upper Midscale"},
    "HY": {"brand": "Hyatt Regency", "parent": "Hyatt", "scale": "Upscale"},
    "BC": {"brand": "Best Western", "parent": "Best Western", "scale": "Midscale"},
    "AC": {"brand": "Accor Hotels", "parent": "Accor", "scale": "Various"},
    "WW": {"brand": "Wyndham Worldwide", "parent": "Wyndham", "scale": "Various"},
}

EXCHANGE_RATES: Dict[str, float] = {
    "USD": 1.00, "EUR": 0.92, "GBP": 0.79, "JPY": 149.50, "SGD": 1.34,
    "CHF": 0.88, "AUD": 1.53, "CAD": 1.36, "THB": 35.80, "INR": 83.20,
}

CABIN_FARE_MAP: Dict[str, Dict[str, list]] = {
    "economy": {"classes": ["Y", "B", "M", "H", "Q", "K", "L", "U", "T", "E"], "refundable": ["Y", "B"], "changeable": ["Y", "B", "M"]},
    "premium_economy": {"classes": ["W", "S", "A"], "refundable": ["W"], "changeable": ["W", "S"]},
    "business": {"classes": ["J", "C", "D", "I"], "refundable": ["J", "C"], "changeable": ["J", "C", "D"]},
    "first": {"classes": ["F", "P", "R"], "refundable": ["F", "P"], "changeable": ["F", "P"]},
}

FARE_CLASS_TO_CABIN: Dict[str, str] = {}
for cabin, info in CABIN_FARE_MAP.items():
    for fc in info["classes"]:
        FARE_CLASS_TO_CABIN[fc] = cabin

CABIN_ORDER = {"economy": 0, "premium_economy": 1, "business": 2, "first": 3}

# Sample flight inventory: (origin, dest, airline, flight_num, dep_time, arr_time, cabin, fare_class, fare_name, base_cents, refundable, changeable, seats)
SAMPLE_FLIGHTS: List[tuple] = [
    ("JFK", "LHR", "BA", "178", "21:00", "09:00+1", "business", "J", "BUSINESS FLEX", 320000, True, True, 9),
    ("JFK", "LHR", "BA", "178", "21:00", "09:00+1", "economy", "M", "STANDARD", 68000, True, True, 9),
    ("JFK", "LHR", "BA", "178", "21:00", "09:00+1", "economy", "Q", "LITE", 42000, False, False, 9),
    ("SFO", "NRT", "UA", "837", "11:00", "14:00+1", "business", "C", "BUSINESS", 280000, True, True, 9),
    ("SFO", "NRT", "UA", "837", "11:00", "14:00+1", "economy", "Y", "FULL FLEX", 120000, True, True, 9),
    ("SFO", "NRT", "UA", "837", "11:00", "14:00+1", "economy", "H", "STANDARD", 85000, False, True, 9),
    ("SIN", "SYD", "SQ", "221", "07:30", "16:55", "premium_economy", "W", "PREFERRED", 98000, True, True, 9),
    ("SIN", "SYD", "SQ", "221", "07:30", "16:55", "economy", "K", "VALUE", 52000, False, False, 9),
    ("CDG", "JFK", "AF", "8", "10:00", "12:30", "business", "J", "BUSINESS FLEX", 340000, True, True, 9),
    ("LHR", "DXB", "EK", "2", "14:30", "00:30+1", "first", "F", "FIRST SUITE", 580000, True, True, 9),
    # Additional routes for more coverage
    ("JFK", "LAX", "AA", "100", "08:00", "11:30", "business", "J", "BUSINESS", 160000, True, True, 9),
    ("JFK", "LAX", "AA", "100", "08:00", "11:30", "economy", "Y", "FULL FLEX", 78000, True, True, 9),
    ("JFK", "LAX", "AA", "100", "08:00", "11:30", "economy", "H", "STANDARD", 45000, False, True, 9),
    ("LHR", "CDG", "BA", "306", "07:00", "09:30", "business", "J", "BUSINESS FLEX", 45000, True, True, 9),
    ("LHR", "CDG", "BA", "306", "07:00", "09:30", "economy", "M", "STANDARD", 15000, True, True, 9),
    ("SFO", "ORD", "UA", "124", "09:00", "15:30", "business", "C", "BUSINESS", 120000, True, True, 9),
    ("SFO", "ORD", "UA", "124", "09:00", "15:30", "economy", "Y", "FULL FLEX", 58000, True, True, 9),
    ("SFO", "ORD", "UA", "124", "09:00", "15:30", "economy", "H", "STANDARD", 35000, False, True, 9),
    ("NRT", "SIN", "SQ", "12", "10:00", "16:00", "premium_economy", "W", "PREFERRED", 110000, True, True, 9),
    ("NRT", "SIN", "SQ", "12", "10:00", "16:00", "economy", "K", "VALUE", 48000, False, False, 9),
]

# Sample hotel inventory: (city_iata, chain_code, property_id, name, room_type, nightly_rate_cents, cancellation_policy)
SAMPLE_HOTELS: List[tuple] = [
    ("NYC", "CY", "JFK01", "Courtyard by Marriott JFK Airport", "Standard Room", 18000, "Free cancellation up to 24h before check-in"),
    ("NYC", "HI", "NYC01", "Hilton Midtown Manhattan", "Standard Room", 32000, "Free cancellation up to 48h before check-in"),
    ("NYC", "MR", "NYC02", "Marriott Marquis Times Square", "Standard Room", 28000, "Free cancellation up to 24h before check-in"),
    ("LON", "CP", "LHR01", "Holiday Inn Express London Heathrow", "Standard Room", 15000, "Free cancellation up to 24h before check-in"),
    ("LON", "HI", "LON01", "Hilton London Metropole", "Standard Room", 22000, "Free cancellation up to 48h before check-in"),
    ("LON", "IC", "LON02", "InterContinental London Park Lane", "Standard Room", 45000, "Free cancellation up to 72h before check-in"),
    ("PAR", "AC", "CDG01", "Accor Ibis Paris CDG", "Standard Room", 12000, "Free cancellation up to 24h before check-in"),
    ("PAR", "MR", "PAR01", "Marriott Paris Rive Gauche", "Standard Room", 26000, "Free cancellation up to 24h before check-in"),
    ("TYO", "HY", "NRT01", "Hyatt Regency Tokyo", "Standard Room", 30000, "Free cancellation up to 48h before check-in"),
    ("TYO", "IC", "TYO01", "InterContinental Tokyo Bay", "Standard Room", 35000, "Free cancellation up to 48h before check-in"),
    ("SIN", "MR", "SIN01", "Marriott Singapore Tang Plaza", "Standard Room", 24000, "Free cancellation up to 24h before check-in"),
    ("SIN", "HY", "SIN02", "Hyatt Regency Singapore", "Standard Room", 28000, "Free cancellation up to 24h before check-in"),
    ("DXB", "WW", "DXB01", "Wyndham Dubai Marina", "Standard Room", 20000, "Free cancellation up to 24h before check-in"),
    ("DXB", "HI", "DXB02", "Hilton Dubai Jumeirah", "Standard Room", 35000, "Free cancellation up to 48h before check-in"),
    ("FRA", "HI", "FRA01", "Hilton Frankfurt Airport", "Standard Room", 18000, "Free cancellation up to 24h before check-in"),
    ("FRA", "CP", "FRA02", "Holiday Inn Frankfurt Airport", "Standard Room", 14000, "Free cancellation up to 24h before check-in"),
    ("SFO", "CY", "SFO01", "Courtyard by Marriott San Francisco Downtown", "Standard Room", 22000, "Free cancellation up to 24h before check-in"),
    ("SFO", "HH", "SFO02", "Hampton Inn San Francisco Airport", "Standard Room", 16000, "Free cancellation up to 24h before check-in"),
    ("LAX", "HI", "LAX01", "Hilton Los Angeles Airport", "Standard Room", 19000, "Free cancellation up to 24h before check-in"),
    ("LAX", "BC", "LAX02", "Best Western Plus LAX", "Standard Room", 13000, "Free cancellation up to 24h before check-in"),
]

# IATA city codes for hotel searches (mapping from city name to code used in SAMPLE_HOTELS)
CITY_IATA_TO_AIRPORT: Dict[str, str] = {
    "NYC": "JFK", "LON": "LHR", "PAR": "CDG", "TYO": "NRT", "SIN": "SIN",
    "DXB": "DXB", "FRA": "FRA", "SFO": "SFO", "LAX": "LAX",
}

# PNR character set (no 0,O,1,I,L for clarity)
PNR_CHARS = "23456789ABCDEFGHJKMNPQRSTUVWXYZ"

# ---------------------------------------------------------------------------
# Helper functions
# ---------------------------------------------------------------------------

def _parse_dt(s: str) -> datetime:
    """Parse ISO-8601 datetime string, always returning timezone-aware."""
    dt = datetime.fromisoformat(s.replace("Z", "+00:00"))
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt

def _format_dt(dt: datetime) -> str:
    """Format datetime as ISO-8601 string."""
    return dt.strftime("%Y-%m-%dT%H:%M:%SZ")

def _parse_date(s: str) -> date:
    """Parse YYYY-MM-DD date string."""
    return date.fromisoformat(s)

def _fmt_date(d: date) -> str:
    return d.isoformat()

def _now(state) -> datetime:
    return _parse_dt(state.current_time)

def _today(state) -> date:
    return _now(state).date()

def _next_id(state: Any, prefix: str) -> str:
    """Generate a deterministic unique ID."""
    n = state.next_id
    state.next_id = n + 1
    return f"{prefix}{n}"

def _pnr_from_counter(counter: int) -> str:
    """Generate a 6-char PNR code deterministically from a counter."""
    chars = []
    for _ in range(6):
        counter, idx = divmod(counter, len(PNR_CHARS))
        chars.append(PNR_CHARS[idx])
    return "".join(chars)

def _ticket_number(counter: int, airline: str = "000") -> str:
    """Generate a 13-digit ticket number: 3-digit airline prefix + 10-digit serial."""
    serial = str(counter).zfill(10)[:10]
    return f"{airline}{serial}"

def _get_cabin_order(cabin: str) -> int:
    return CABIN_ORDER.get(cabin, -1)

def _convert_currency(amount_cents: int, from_currency: str, to_currency: str) -> int:
    """Convert amount from one currency to another using simulated rates."""
    if from_currency == to_currency:
        return amount_cents
    usd_amount = amount_cents / EXCHANGE_RATES.get(from_currency, 1.0)
    return int(round(usd_amount * EXCHANGE_RATES.get(to_currency, 1.0)))

# ---------------------------------------------------------------------------
# Pydantic Models
# ---------------------------------------------------------------------------

class Company(BaseModel):
    id: str = Field(..., description="Unique identifier, prefix 'comp_'")
    name: str = Field(..., max_length=200, description="Company legal name")
    default_currency: str = Field(default="USD", pattern=r"^[A-Z]{3}$", description="ISO 4217 currency code")
    advance_booking_days: int = Field(default=0, ge=0, le=365, description="Minimum days before departure a booking must be made")
    require_approval_above: int = Field(default=50000, ge=0, description="Trip total in cents above which approval is required")
    created: str = Field(default="", description="Timestamp when company was registered")
    metadata: Dict[str, str] = Field(default={}, description="Arbitrary key-value data")

class Traveler(BaseModel):
    id: str = Field(..., description="Unique identifier, prefix 'trav_'")
    company_id: str = Field(..., description="Foreign key to Company")
    manager_id: Optional[str] = Field(default=None, description="Foreign key to another Traveler")
    first_name: str = Field(..., max_length=60, description="Given name")
    last_name: str = Field(..., max_length=60, description="Surname")
    email: str = Field(..., max_length=254, description="Work email")
    phone: Optional[str] = Field(default="", max_length=20, description="Contact phone")
    department: Optional[str] = Field(default="", max_length=100, description="Department name")
    cost_center: Optional[str] = Field(default=None, max_length=50, description="Cost center code")
    preferred_cabin: str = Field(default="economy", pattern=r"^(economy|premium_economy|business|first)$", description="Cabin preference")
    loyalty_airline: Optional[str] = Field(default=None, pattern=r"^[A-Z]{2}$", description="Preferred IATA airline code")
    loyalty_number: Optional[str] = Field(default=None, max_length=20, description="Frequent flyer number")
    role: str = Field(default="employee", pattern=r"^(employee|manager|admin)$", description="Authorization level")
    active: bool = Field(default=True, description="Whether traveler can book")
    created: str = Field(default="", description="When added to system")
    metadata: Dict[str, str] = Field(default={}, description="Arbitrary key-value data")

class TravelPolicy(BaseModel):
    id: str = Field(..., description="Unique identifier, prefix 'pol_'")
    company_id: str = Field(..., description="Owning company")
    name: str = Field(..., max_length=120, description="Policy name")
    applicable_departments: Optional[List[str]] = Field(default=None, description="Restrict to departments; null = all")
    max_flight_amount_cents: Optional[int] = Field(default=None, ge=0, description="Maximum per flight segment in cents")
    max_hotel_nightly_cents: Optional[int] = Field(default=None, ge=0, description="Maximum per hotel night in cents")
    allowed_cabins: List[str] = Field(default=["economy", "premium_economy"], description="Cabin classes allowed under this policy")
    preferred_airlines: Optional[List[str]] = Field(default=None, description="Preferred IATA codes")
    blacklisted_airlines: Optional[List[str]] = Field(default=None, description="IATA codes not allowed")
    advance_days_required: int = Field(default=0, ge=0, le=180, description="Must book at least this many days before departure")
    weekend_stay_required: bool = Field(default=False, description="Requires a Saturday night stay for lowest fare")
    approval_threshold_cents: int = Field(default=50000, ge=0, description="Trips exceeding this total require manager approval")
    active: bool = Field(default=True, description="Whether policy is currently enforced")
    created: str = Field(default="", description="When policy was created")

class FlightSegment(BaseModel):
    id: str = Field(..., description="Unique identifier, prefix 'flt_'")
    booking_id: Optional[str] = Field(default=None, description="Foreign key to Booking")
    status: str = Field(default="pending", pattern=r"^(pending|confirmed|waitlisted|ticketed|checked_in|boarded|no_show|cancelled|schedule_changed)$", description="GDS status")
    airline: str = Field(..., pattern=r"^[A-Z]{2}$", description="IATA 2-letter code")
    flight_number: str = Field(..., pattern=r"^[A-Z0-9]{1,4}$", description="Flight number")
    departure_iata: str = Field(..., pattern=r"^[A-Z]{3}$", description="Departure airport code")
    arrival_iata: str = Field(..., pattern=r"^[A-Z]{3}$", description="Arrival airport code")
    departure_datetime: str = Field(..., description="Scheduled departure (local time ISO-8601)")
    arrival_datetime: str = Field(..., description="Scheduled arrival (local time ISO-8601)")
    fare_class: str = Field(default="Y", pattern=r"^(J|C|D|I|W|Y|B|M|H|Q|K|L|U|T|E|F|P|R|S|A)$", description="Booking fare class")
    cabin: str = Field(default="economy", pattern=r"^(economy|premium_economy|business|first)$", description="Travel cabin")
    fare_name: str = Field(default="STANDARD", max_length=60, description="Branded fare name")
    refundable: bool = Field(default=False, description="Whether fare is refundable")
    changeable: bool = Field(default=False, description="Whether changes are allowed without penalty")
    base_price_cents: int = Field(..., ge=0, description="Base fare before taxes/fees")
    tax_fees_cents: int = Field(default=0, ge=0, description="Taxes and carrier-imposed fees")
    total_price_cents: int = Field(..., ge=0, description="base_price + tax/fees")
    currency: str = Field(default="USD", pattern=r"^[A-Z]{3}$", description="Price currency")
    last_ticketing_date: Optional[str] = Field(default=None, description="Deadline to ticket before auto-cancel")
    instant_ticketing_required: bool = Field(default=False, description="Must ticket immediately on booking")
    pnr_reference: Optional[str] = Field(default=None, pattern=r"^[A-Z0-9]{6}$", description="GDS booking reference")
    ticket_number: Optional[str] = Field(default=None, max_length=14, description="E-ticket number once issued")
    created: str = Field(default="", description="When segment was created")
    updated: str = Field(default="", description="Last modification timestamp")

    @model_validator(mode="after")
    def _total_consistency(self):
        if self.total_price_cents < self.base_price_cents:
            # auto-calculate
            object.__setattr__(self, "total_price_cents", self.base_price_cents + self.tax_fees_cents)
        return self

class HotelStay(BaseModel):
    id: str = Field(..., description="Unique identifier, prefix 'htl_'")
    booking_id: Optional[str] = Field(default=None, description="Foreign key to Booking")
    status: str = Field(default="pending", pattern=r"^(pending|confirmed|cancelled|no_show|checked_in|checked_out)$", description="Booking status")
    hotel_name: str = Field(..., max_length=200, description="Name of the hotel property")
    hotel_chain_code: str = Field(..., pattern=r"^[A-Z]{2}$", description="GDS chain code")
    hotel_property_id: str = Field(..., max_length=20, description="Property ID within chain")
    check_in_date: str = Field(..., description="Check-in date (YYYY-MM-DD)")
    check_out_date: str = Field(..., description="Check-out date (YYYY-MM-DD)")
    room_type: str = Field(default="Standard Room", max_length=100, description="Description of room")
    nightly_rate_cents: int = Field(..., ge=0, description="Price per night in cents")
    total_nights: int = Field(..., ge=1, le=30, description="Number of nights")
    total_price_cents: int = Field(..., ge=0, description="Total stay cost in cents")
    currency: str = Field(default="USD", pattern=r"^[A-Z]{3}$", description="ISO 4217 currency code")
    confirmation_number: Optional[str] = Field(default=None, max_length=20, description="Hotel provider confirmation code")
    cancellation_policy: str = Field(default="Free cancellation up to 24h before check-in", max_length=500, description="Hotel cancellation/penalty policy")
    created: str = Field(default="", description="When created")
    updated: str = Field(default="", description="Last modification")

class ApprovalRequest(BaseModel):
    id: str = Field(..., description="Unique identifier, prefix 'apr_'")
    booking_id: str = Field(..., description="Booking needing approval")
    requester_id: str = Field(..., description="Traveler requesting")
    approver_id: Optional[str] = Field(default=None, description="Assigned approver")
    status: str = Field(default="pending", pattern=r"^(pending|approved|rejected|escalated|withdrawn|expired)$", description="Approval lifecycle")
    reason: Optional[str] = Field(default=None, max_length=1000, description="Traveler's justification")
    rejection_reason: Optional[str] = Field(default=None, max_length=500, description="Why it was rejected")
    escalated_to_id: Optional[str] = Field(default=None, description="Higher authority if escalated")
    created: str = Field(default="", description="When created")
    decided_at: Optional[str] = Field(default=None, description="When approved/rejected")
    expires_at: str = Field(..., description="72 hours from creation")

class Booking(BaseModel):
    id: str = Field(..., description="Unique identifier, prefix 'bkg_'")
    company_id: str = Field(..., description="Owning company")
    traveler_id: str = Field(..., description="Traveler who will travel")
    manager_id: Optional[str] = Field(default=None, description="Manager who approved")
    status: str = Field(default="draft", pattern=r"^(draft|pending_approval|approved|booked|in_progress|completed|cancelled|partially_cancelled)$", description="Booking lifecycle")
    total_price_cents: int = Field(default=0, ge=0, description="Sum of all segment totals in cents")
    currency: str = Field(default="USD", pattern=r"^[A-Z]{3}$", description="Booking currency")
    purpose: str = Field(default="Business trip", max_length=500, description="Trip description")
    cost_center: Optional[str] = Field(default=None, max_length=50, description="Cost center to charge")
    approval_request_id: Optional[str] = Field(default=None, description="Link to ApprovalRequest if triggered")
    created: str = Field(default="", description="When booking was created")
    updated: str = Field(default="", description="Last modification")
    metadata: Dict[str, str] = Field(default={}, description="Arbitrary data")

class FlightOffer(BaseModel):
    """Ephemeral flight search result."""
    id: str = Field(..., description="Offer ID (used for booking)")
    airline: str = Field(..., description="IATA airline code")
    flight_number: str = Field(..., description="Flight number")
    departure_iata: str = Field(..., description="Departure airport")
    arrival_iata: str = Field(..., description="Arrival airport")
    departure_datetime: str = Field(..., description="Departure time")
    arrival_datetime: str = Field(..., description="Arrival time")
    cabin: str = Field(..., description="Cabin class")
    fare_class: str = Field(..., description="Fare class code")
    fare_name: str = Field(..., description="Branded fare name")
    base_price_cents: int = Field(..., ge=0)
    tax_fees_cents: int = Field(default=0, ge=0)
    total_price_cents: int = Field(..., ge=0)
    currency: str = Field(default="USD")
    refundable: bool = Field(default=False)
    changeable: bool = Field(default=False)
    last_ticketing_date: Optional[str] = Field(default=None)
    number_of_bookable_seats: int = Field(default=9, ge=0, le=9)
    validating_airline: str = Field(..., description="Validating/ticketing airline code")
    created_at: str = Field(default="", description="When this offer was created")

class HotelOffer(BaseModel):
    """Ephemeral hotel search result."""
    id: str = Field(..., description="Offer ID (used for booking)")
    hotel_name: str = Field(..., description="Name of the hotel")
    hotel_chain_code: str = Field(..., description="GDS chain code")
    hotel_property_id: str = Field(..., description="Property ID")
    room_type: str = Field(default="Standard Room")
    nightly_rate_cents: int = Field(..., ge=0)
    total_nights: int = Field(..., ge=1, le=30)
    total_price_cents: int = Field(..., ge=0)
    currency: str = Field(default="USD")
    check_in_date: str = Field(..., description="Check-in date")
    check_out_date: str = Field(..., description="Check-out date")
    cancellation_policy: str = Field(default="Free cancellation up to 24h before check-in")
    number_of_available_rooms: int = Field(default=5, ge=0)
    created_at: str = Field(default="")

class CorporateTravelBookingState(BaseModel):
    """Complete state of the CorporateTravelBooking environment."""
    current_time: str = Field(default="2024-06-01T00:00:00Z", description="Current system datetime")
    next_id: int = Field(default=1000, ge=0, description="Counter for deterministic ID generation")
    companies: Dict[str, Company] = Field(default_factory=dict, description="Registered companies")
    travelers: Dict[str, Traveler] = Field(default_factory=dict, description="Registered travelers")
    policies: Dict[str, TravelPolicy] = Field(default_factory=dict, description="Travel policies")
    bookings: Dict[str, Booking] = Field(default_factory=dict, description="All bookings")
    flight_segments: Dict[str, FlightSegment] = Field(default_factory=dict, description="All flight segments")
    hotel_stays: Dict[str, HotelStay] = Field(default_factory=dict, description="All hotel stays")
    approval_requests: Dict[str, ApprovalRequest] = Field(default_factory=dict, description="Approval requests")
    flight_offers: Dict[str, FlightOffer] = Field(default_factory=dict, description="Active flight search offers")
    hotel_offers: Dict[str, HotelOffer] = Field(default_factory=dict, description="Active hotel search offers")
    used_pnrs: Dict[str, str] = Field(default_factory=dict, description="PNR codes in use (code->segment_id)")
    pnr_counter: int = Field(default=0, ge=0, description="Counter for PNR generation")

DATABASE_SCHEMA = [
    Company, Traveler, TravelPolicy, FlightSegment, HotelStay,
    ApprovalRequest, Booking, FlightOffer, HotelOffer,
    CorporateTravelBookingState,
]

# ---------------------------------------------------------------------------
# Environment Class
# ---------------------------------------------------------------------------

class CorporateTravelBooking:
    """Corporate travel booking environment — search, book, approve, change, cancel."""

    def __init__(self, config: dict):
        self.config = CorporateTravelBookingState(**config)
        # Ensure default time is set
        if not self.config.current_time:
            self.config.current_time = "2024-06-01T00:00:00Z"
        # Initialize with a sample company and admin if empty
        if not self.config.companies:
            self._seed_initial_data()

    def _seed_initial_data(self):
        """Seed initial reference data if state is empty."""
        now = self.config.current_time
        # Create a default company
        comp_id = _next_id(self.config, "comp_")
        self.config.companies[comp_id] = Company(
            id=comp_id,
            name="Acme Corporation",
            default_currency="USD",
            advance_booking_days=0,
            require_approval_above=50000,
            created=now,
        )
        # Create a default admin traveler
        admin_id = _next_id(self.config, "trav_")
        self.config.travelers[admin_id] = Traveler(
            id=admin_id,
            company_id=comp_id,
            first_name="Admin",
            last_name="User",
            email="admin@acme.com",
            role="admin",
            created=now,
        )
        # Create a default travel policy
        pol_id = _next_id(self.config, "pol_")
        self.config.policies[pol_id] = TravelPolicy(
            id=pol_id,
            company_id=comp_id,
            name="Default Policy",
            allowed_cabins=["economy", "premium_economy"],
            approval_threshold_cents=50000,
            created=now,
        )

    # ======================================================================
    # Internal helpers
    # ======================================================================

    def _get_company(self, company_id: str) -> Company:
        if company_id not in self.config.companies:
            raise ValueError(f"COMPANY_NOT_FOUND: Company '{company_id}' not found")
        return self.config.companies[company_id]

    def _get_traveler(self, traveler_id: str) -> Traveler:
        if traveler_id not in self.config.travelers:
            raise ValueError(f"TRAVELER_NOT_FOUND: Traveler '{traveler_id}' not found")
        return self.config.travelers[traveler_id]

    def _get_booking(self, booking_id: str) -> Booking:
        if booking_id not in self.config.bookings:
            raise ValueError(f"BOOKING_NOT_FOUND: Booking '{booking_id}' not found")
        return self.config.bookings[booking_id]

    def _get_segment(self, segment_id: str) -> FlightSegment:
        if segment_id not in self.config.flight_segments:
            raise ValueError(f"SEGMENT_NOT_FOUND: Segment '{segment_id}' not found")
        return self.config.flight_segments[segment_id]

    def _get_approval(self, approval_id: str) -> ApprovalRequest:
        if approval_id not in self.config.approval_requests:
            raise ValueError(f"APPROVAL_NOT_FOUND: Approval request '{approval_id}' not found")
        return self.config.approval_requests[approval_id]

    def _now_dt(self) -> datetime:
        return _parse_dt(self.config.current_time)

    def _now_str(self) -> str:
        return self.config.current_time

    def _update_time(self) -> str:
        return self.config.current_time

    def _get_applicable_policy(self, company_id: str, traveler: Traveler) -> Optional[TravelPolicy]:
        """Find the first active policy matching the traveler's company and department."""
        applicable = []
        for pol in self.config.policies.values():
            if pol.company_id != company_id or not pol.active:
                continue
            if pol.applicable_departments is not None:
                if traveler.department not in pol.applicable_departments:
                    continue
            applicable.append(pol)
        if not applicable:
            return None
        # Return the most specific (first matching)
        return applicable[0]

    def _check_policy_violations(self, company_id: str, traveler: Traveler, segments: List[dict]) -> List[str]:
        """Check all policy rules against the requested segments. Returns list of violation messages."""
        violations = []
        policy = self._get_applicable_policy(company_id, traveler)
        if policy is None:
            return violations

        for seg in segments:
            seg_type = seg.get("type")
            offer_id = seg.get("offer_id")

            if seg_type == "flight":
                offer = self.config.flight_offers.get(offer_id)
                if not offer:
                    violations.append(f"SEGMENT_PRICE_EXCEEDS_POLICY_MAX: Flight offer {offer_id} not found or expired")
                    continue

                # Check cabin allowance
                if offer.cabin not in policy.allowed_cabins:
                    violations.append(
                        f"POLICY_VIOLATION: Cabin class '{offer.cabin}' for flight {offer.airline}{offer.flight_number} "
                        f"not allowed by policy. Allowed: {policy.allowed_cabins}"
                    )

                # Check max flight amount
                if policy.max_flight_amount_cents is not None and offer.total_price_cents > policy.max_flight_amount_cents:
                    violations.append(
                        f"POLICY_VIOLATION: Flight {offer.airline}{offer.flight_number} price "
                        f"${offer.total_price_cents/100:.2f} exceeds policy max of "
                        f"${policy.max_flight_amount_cents/100:.2f}"
                    )

                # Check blacklisted airlines
                if policy.blacklisted_airlines and offer.airline in policy.blacklisted_airlines:
                    violations.append(
                        f"POLICY_VIOLATION: Airline {offer.airline} is blacklisted by policy"
                    )

                # Check advance booking days
                dep_date = _parse_date(offer.departure_datetime[:10])
                today = _today(self.config)
                days_ahead = (dep_date - today).days
                if days_ahead < policy.advance_days_required:
                    violations.append(
                        f"UNMET_ADVANCE_BOOKING: Flight must be booked at least {policy.advance_days_required} "
                        f"days before departure, but only {days_ahead} days ahead"
                    )

            elif seg_type == "hotel":
                offer = self.config.hotel_offers.get(offer_id)
                if not offer:
                    violations.append(f"SEGMENT_PRICE_EXCEEDS_POLICY_MAX: Hotel offer {offer_id} not found or expired")
                    continue

                # Check max hotel nightly rate
                if policy.max_hotel_nightly_cents is not None and offer.nightly_rate_cents > policy.max_hotel_nightly_cents:
                    violations.append(
                        f"POLICY_VIOLATION: Hotel {offer.hotel_name} nightly rate "
                        f"${offer.nightly_rate_cents/100:.2f} exceeds policy max of "
                        f"${policy.max_hotel_nightly_cents/100:.2f}"
                    )

        return violations

    def _check_advance_booking_window(self, segments: List[dict]):
        """Check C3: booking must be at least 2h before departure and not more than 365 days ahead."""
        now = self._now_dt()
        for seg in segments:
            seg_type = seg.get("type")
            if seg_type == "flight":
                offer = self.config.flight_offers.get(seg["offer_id"])
                if not offer:
                    continue
                dep_dt = _parse_dt(offer.departure_datetime)
                diff = dep_dt - now
                if diff.total_seconds() < 7200:  # 2 hours
                    raise ValueError(f"UNMET_ADVANCE_BOOKING: Flight {offer.airline}{offer.flight_number} departure "
                                     f"is less than 2 hours from now")
                if diff.days > 365:
                    raise ValueError(f"UNMET_ADVANCE_BOOKING: Flight cannot be booked more than 365 days in advance")

    def _check_traveler_active_bookings(self, traveler_id: str):
        """Check C7: Active booking limits."""
        now_dt = self._now_dt()
        count_overlap = 0
        total_active = 0
        for bkg in self.config.bookings.values():
            if bkg.traveler_id != traveler_id:
                continue
            if bkg.status in ("booked", "in_progress"):
                total_active += 1
                # Check for overlap: any future-dated segment (flight or hotel)
                has_future = False
                for seg in self.config.flight_segments.values():
                    if seg.booking_id == bkg.id and seg.status not in ("cancelled",):
                        arr_dt = _parse_dt(seg.arrival_datetime)
                        if arr_dt > now_dt:
                            has_future = True
                            break
                if not has_future:
                    for htl in self.config.hotel_stays.values():
                        if htl.booking_id == bkg.id and htl.status not in ("cancelled",):
                            co_dt = _parse_date(htl.check_out_date)
                            co_dt_full = datetime(co_dt.year, co_dt.month, co_dt.day, tzinfo=timezone.utc)
                            if co_dt_full > now_dt:
                                has_future = True
                                break
                if has_future:
                    count_overlap += 1
            elif bkg.status in ("draft", "pending_approval", "approved"):
                total_active += 1

        if count_overlap >= 3:
            raise ValueError(
                f"ACTIVE_BOOKING_LIMIT: Traveler already has {count_overlap} active "
                f"bookings with overlapping dates (max 3)"
            )
        if total_active >= 10:
            raise ValueError(
                f"ACTIVE_BOOKING_LIMIT: Traveler already has {total_active} total active bookings (max 10)"
            )

    def _check_segment_count(self, segments_count: int):
        """Check C1: Max 8 segments per booking."""
        if segments_count > 8:
            raise ValueError("MAX_SEGMENTS_EXCEEDED: A booking cannot have more than 8 segments")

    def _check_single_airline(self, flight_segments_data: List[dict]):
        """Check C10: All flight segments must be on same validating airline."""
        if not flight_segments_data:
            return
        validating = None
        for sd in flight_segments_data:
            offer = self.config.flight_offers.get(sd["offer_id"])
            if not offer:
                continue
            va = offer.validating_airline
            if validating is None:
                validating = va
            elif va != validating:
                raise ValueError(
                    f"SINGLE_AIRLINE_VIOLATION: Flight segments must be on a single airline ticket. "
                    f"Offer {offer.id} uses {va}, but previous segments use {validating}. "
                    f"Interline agreement not supported."
                )

    def _issue_pnr(self) -> str:
        """Generate a unique PNR code."""
        for _ in range(100):
            pnr = _pnr_from_counter(self.config.pnr_counter)
            self.config.pnr_counter += 1
            if pnr not in self.config.used_pnrs:
                return pnr
        raise RuntimeError("Could not generate unique PNR code")

    def _book_segments(self, booking_id: str, segments: List[dict], now_str: str):
        """Create flight segments and hotel stays for a booking."""
        flight_segment_ids = []
        hotel_segment_ids = []

        for seg in segments:
            seg_type = seg.get("type")

            if seg_type == "flight":
                offer = self.config.flight_offers.get(seg["offer_id"])
                if not offer:
                    raise ValueError(f"OFFER_EXPIRED: Flight offer {seg['offer_id']} not found")
                if offer.number_of_bookable_seats < 1:
                    raise ValueError(f"OFFER_EXPIRED: No available seats for offer {offer.id}")

                # Decrement seats
                offer.number_of_bookable_seats -= 1

                # Determine last_ticketing_date
                dep_date = _parse_date(offer.departure_datetime[:10])
                last_ticket = _fmt_date(dep_date - timedelta(days=1))  # T-1

                pnr = self._issue_pnr()
                self.config.used_pnrs[pnr] = ""

                seg_id = _next_id(self.config, "flt_")
                segment = FlightSegment(
                    id=seg_id,
                    booking_id=booking_id,
                    status="confirmed",
                    airline=offer.airline,
                    flight_number=offer.flight_number,
                    departure_iata=offer.departure_iata,
                    arrival_iata=offer.arrival_iata,
                    departure_datetime=offer.departure_datetime,
                    arrival_datetime=offer.arrival_datetime,
                    fare_class=offer.fare_class,
                    cabin=offer.cabin,
                    fare_name=offer.fare_name,
                    refundable=offer.refundable,
                    changeable=offer.changeable,
                    base_price_cents=offer.base_price_cents,
                    tax_fees_cents=offer.tax_fees_cents,
                    total_price_cents=offer.total_price_cents,
                    currency=offer.currency,
                    last_ticketing_date=last_ticket,
                    instant_ticketing_required=False,
                    pnr_reference=pnr,
                    created=now_str,
                    updated=now_str,
                )

                # Handle instant ticketing
                if offer.fare_name in ("LITE", "NOBAG") or not offer.refundable:
                    # Some basic fares may require instant ticketing
                    if offer.fare_name == "LITE":
                        segment.instant_ticketing_required = True

                self.config.flight_segments[seg_id] = segment
                self.config.used_pnrs[pnr] = seg_id
                flight_segment_ids.append(seg_id)

                # Auto-ticket if instant_ticketing_required
                if segment.instant_ticketing_required:
                    seg = self.config.flight_segments[seg_id]
                    seg.status = "ticketed"
                    ticket_num = _ticket_number(self.config.next_id, self._airline_prefix(offer.airline))
                    self.config.next_id += 1
                    seg.ticket_number = ticket_num
                    seg.updated = now_str

            elif seg_type == "hotel":
                offer = self.config.hotel_offers.get(seg["offer_id"])
                if not offer:
                    raise ValueError(f"OFFER_EXPIRED: Hotel offer {seg['offer_id']} not found")
                if offer.number_of_available_rooms < 1:
                    raise ValueError(f"OFFER_EXPIRED: No available rooms for offer {offer.id}")

                offer.number_of_available_rooms -= 1

                # Generate confirmation number
                conf_num = "HTL" + str(self.config.next_id)[:17]
                self.config.next_id += 1

                seg_id = _next_id(self.config, "htl_")
                stay = HotelStay(
                    id=seg_id,
                    booking_id=booking_id,
                    status="confirmed",
                    hotel_name=offer.hotel_name,
                    hotel_chain_code=offer.hotel_chain_code,
                    hotel_property_id=offer.hotel_property_id,
                    room_type=offer.room_type,
                    nightly_rate_cents=offer.nightly_rate_cents,
                    total_nights=offer.total_nights,
                    total_price_cents=offer.total_price_cents,
                    currency=offer.currency,
                    check_in_date=offer.check_in_date,
                    check_out_date=offer.check_out_date,
                    cancellation_policy=offer.cancellation_policy,
                    confirmation_number=conf_num,
                    created=now_str,
                    updated=now_str,
                )
                self.config.hotel_stays[seg_id] = stay
                hotel_segment_ids.append(seg_id)

        return flight_segment_ids, hotel_segment_ids

    def _compute_total(self, segments: List[dict]) -> int:
        """Compute total price from segment offers."""
        total = 0
        currency = None
        for seg in segments:
            seg_type = seg.get("type")
            offer_id = seg.get("offer_id")
            if seg_type == "flight":
                offer = self.config.flight_offers.get(offer_id)
            else:
                offer = self.config.hotel_offers.get(offer_id)
            if offer:
                if currency is None:
                    currency = offer.currency
                total += offer.total_price_cents
        return total

    def _get_currency(self, segments: List[dict]) -> str:
        for seg in segments:
            seg_type = seg.get("type")
            offer_id = seg.get("offer_id")
            if seg_type == "flight":
                offer = self.config.flight_offers.get(offer_id)
            else:
                offer = self.config.hotel_offers.get(offer_id)
            if offer:
                return offer.currency
        return "USD"

    def _airline_prefix(self, airline_code: str) -> str:
        """Get a 3-digit airline prefix for ticket numbers (simulated)."""
        mapping = {
            "AA": "001", "UA": "016", "DL": "006", "BA": "125", "LH": "020",
            "AF": "057", "SQ": "618", "EK": "176", "QR": "157", "CX": "160",
            "JL": "131", "KE": "180", "NH": "205", "IB": "075", "AZ": "055",
            "TK": "235", "KL": "074", "AY": "105", "VS": "932", "AC": "014",
        }
        return mapping.get(airline_code, "000")

    def _compute_cancellation_penalty(self, segment: FlightSegment, now_str: str,
                                      booking_created: str, reason: str) -> dict:
        """Compute cancellation penalty for a flight segment based on rules R4/R5.
        Returns dict with refund_amount, penalty_amount, base_forfeited, taxes_refunded.
        """
        now_dt = _parse_dt(now_str)
        dep_dt = _parse_dt(segment.departure_datetime)
        bkg_dt = _parse_dt(booking_created)

        # Time to departure in hours
        hours_to_departure = (dep_dt - now_dt).total_seconds() / 3600
        # Time since booking in hours
        hours_since_booking = (now_dt - bkg_dt).total_seconds() / 3600

        base = segment.base_price_cents
        taxes = segment.tax_fees_cents
        total = segment.total_price_cents

        # R4: 24-hour risk-free cancellation window
        # If cancelled within 24h of booking, and booking was made >7 days before departure
        days_to_departure = (dep_dt.date() - bkg_dt.date()).days
        if hours_since_booking <= 24 and days_to_departure > 7:
            return {
                "refund_amount": total,
                "penalty_amount": 0,
                "base_forfeited": 0,
                "taxes_refunded": taxes,
                "rule_applied": "24-hour risk-free cancellation",
            }

        # R5: Cascading cancellation penalties
        if not segment.refundable:
            # Nonrefundable: forfeit base, refund taxes if carrier policy allows
            # For LITE/STANDARD, forfeit all
            if segment.fare_name in ("LITE", "NOBAG"):
                return {
                    "refund_amount": 0,
                    "penalty_amount": total,
                    "base_forfeited": base,
                    "taxes_refunded": 0,
                    "rule_applied": "Nonrefundable LITE fare - no refund",
                }
            else:
                # Some taxes may be refundable
                refundable_taxes = int(taxes * 0.7)  # Simulate partial tax refund
                return {
                    "refund_amount": refundable_taxes,
                    "penalty_amount": total - refundable_taxes,
                    "base_forfeited": base,
                    "taxes_refunded": refundable_taxes,
                    "rule_applied": "Nonrefundable fare - base forfeited, partial tax refund",
                }
        else:
            # Refundable: penalty based on time to departure
            if hours_to_departure <= 24:
                penalty = base  # 100% of base
            elif hours_to_departure <= 168:  # 24h to 7 days
                penalty = int(base * 0.5)  # 50% of base
            else:
                penalty = 0  # No penalty if 7+ days out

            refund = total - penalty
            return {
                "refund_amount": refund,
                "penalty_amount": penalty,
                "base_forfeited": min(penalty, base),
                "taxes_refunded": taxes if penalty < total else 0,
                "rule_applied": f"Refundable fare - penalty {penalty} cents",
            }

    def _execute_auto_cancellations(self):
        """Check ticketing deadlines and approval expiry on time advance (R3, R7)."""
        now_str = self._now_str()
        now_dt = self._now_dt()
        changes = False

        # R3: Ticketing deadline enforcement
        for seg_id, seg in list(self.config.flight_segments.items()):
            if seg.status == "confirmed" and seg.last_ticketing_date:
                deadline = _parse_date(seg.last_ticketing_date)
                if now_dt.date() > deadline:
                    # Auto-cancel
                    seg.status = "cancelled"
                    seg.updated = now_str
                    changes = True

                    # Release inventory (simplified - no tracking back to offers)

                    # Recompute booking total price
                    if seg.booking_id:
                        bkg = self.config.bookings.get(seg.booking_id)
                        if bkg:
                            new_total = 0
                            for s in self.config.flight_segments.values():
                                if s.booking_id == bkg.id and s.status not in ("cancelled", "no_show"):
                                    new_total += s.total_price_cents
                            for h in self.config.hotel_stays.values():
                                if h.booking_id == bkg.id and h.status not in ("cancelled", "no_show"):
                                    new_total += h.total_price_cents
                            bkg.total_price_cents = new_total
                            bkg.updated = now_str

                    # Check if booking has no remaining ticketed flights
                    if seg.booking_id:
                        bkg = self.config.bookings.get(seg.booking_id)
                        if bkg:
                            remaining_flights = [
                                s for s in self.config.flight_segments.values()
                                if s.booking_id == bkg.id and s.status not in ("cancelled", "no_show")
                            ]
                            if not remaining_flights:
                                # Also check hotel stays
                                remaining_hotels = [
                                    h for h in self.config.hotel_stays.values()
                                    if h.booking_id == bkg.id and h.status not in ("cancelled", "no_show")
                                ]
                                if not remaining_hotels:
                                    bkg.status = "cancelled"
                                    bkg.updated = now_str
                                else:
                                    bkg.status = "partially_cancelled"
                                    bkg.updated = now_str

        # R7: Approval expiry (72h)
        for apr_id, apr in list(self.config.approval_requests.items()):
            if apr.status == "pending":
                expires_dt = _parse_dt(apr.expires_at)
                if now_dt >= expires_dt:
                    apr.status = "expired"
                    apr.decided_at = now_str
                    changes = True
                    # Return booking to draft
                    bkg = self.config.bookings.get(apr.booking_id)
                    if bkg and bkg.status == "pending_approval":
                        bkg.status = "draft"
                        bkg.approval_request_id = None
                        bkg.updated = now_str

        return changes

    # ======================================================================
    # Tools
    # ======================================================================

    @tool
    def search_flights(self, origin_iata: str, destination_iata: str, departure_date: str,
                       return_date: Optional[str] = None, adults: int = 1,
                       cabin: str = "economy", non_stop: bool = False,
                       max_results: int = 10) -> list:
        """Search simulated GDS inventory for flight offers.

        Args:
            origin_iata: Departure airport IATA code (3 letters).
            destination_iata: Arrival airport IATA code (3 letters).
            departure_date: Departure date in YYYY-MM-DD format.
            return_date: Optional return date for round trips (YYYY-MM-DD).
            adults: Number of adult passengers (1-9).
            cabin: Cabin class: economy, premium_economy, business, first.
            non_stop: Only show direct flights.
            max_results: Maximum offers to return (up to 50).

        Returns:
            List of FlightOffer objects with price, availability, and fare details.
        """
        # Validate IATA codes
        if origin_iata not in AIRPORTS:
            return [{"error": f"INVALID_IATA_CODE: Unknown origin airport '{origin_iata}'"}]
        if destination_iata not in AIRPORTS:
            return [{"error": f"INVALID_IATA_CODE: Unknown destination airport '{destination_iata}'"}]

        # Validate date
        try:
            dep_date = _parse_date(departure_date)
        except ValueError:
            return [{"error": f"DATES_IN_PAST: Invalid departure date '{departure_date}'"}]

        today = _today(self.config)
        if dep_date < today:
            return [{"error": f"DATES_IN_PAST: Departure date {departure_date} is before current date"}]

        if adults < 1 or adults > 9:
            return [{"error": f"INVALID_PASSENGER_COUNT: Adults must be 1-9, got {adults}"}]

        cabin = cabin.lower()
        if cabin not in CABIN_ORDER:
            return [{"error": f"INVALID_CABIN: Unknown cabin '{cabin}'"}]

        max_results = min(max_results, 50)

        now_str = self._now_str()
        results = []

        # Build offers from sample flight inventory
        offer_count = 0
        for flight in SAMPLE_FLIGHTS:
            (f_origin, f_dest, f_airline, f_flight_num, f_dep_time, f_arr_time,
             f_cabin, f_fare_class, f_fare_name, f_base, f_refundable, f_changeable, f_seats) = flight

            # Check route
            if f_origin != origin_iata or f_dest != destination_iata:
                continue

            # Check cabin
            if f_cabin != cabin:
                continue

            # Check non_stop (all our sample flights are direct)
            if non_stop and f_arr_time.endswith("+1"):
                # It's a direct flight, just with +1 day arrival - still non-stop
                pass

            # Parse times
            dep_hour, dep_min = map(int, f_dep_time.split(":"))

            # Handle +1 day arrival
            arr_hour, arr_min = map(int, f_arr_time[:5].split(":"))
            next_day = "+1" in f_arr_time

            dep_dt = datetime(dep_date.year, dep_date.month, dep_date.day, dep_hour, dep_min)
            arr_date = dep_date + timedelta(days=1) if next_day else dep_date
            arr_dt = datetime(arr_date.year, arr_date.month, arr_date.day, arr_hour, arr_min)

            # Build offer
            offer_id = f"off_{origin_iata}_{destination_iata}_{f_airline}{f_flight_num}_{departure_date}_{f_fare_class}_{offer_count}"
            offer_count += 1

            # Compute taxes (simulated: ~12% of base)
            taxes = int(f_base * 0.12)
            total = f_base + taxes

            # Last ticketing date: day before departure
            last_ticket = _fmt_date(dep_date - timedelta(days=1))

            offer = FlightOffer(
                id=offer_id,
                airline=f_airline,
                flight_number=f_flight_num,
                departure_iata=f_origin,
                arrival_iata=f_dest,
                departure_datetime=_format_dt(dep_dt),
                arrival_datetime=_format_dt(arr_dt),
                cabin=f_cabin,
                fare_class=f_fare_class,
                fare_name=f_fare_name,
                base_price_cents=f_base,
                tax_fees_cents=taxes,
                total_price_cents=total,
                currency="USD",
                refundable=f_refundable,
                changeable=f_changeable,
                last_ticketing_date=last_ticket,
                number_of_bookable_seats=f_seats,
                validating_airline=f_airline,
                created_at=now_str,
            )

            self.config.flight_offers[offer_id] = offer
            results.append(offer.model_dump())

        if not results:
            return [{"error": f"NO_FLIGHTS_FOUND: No flights matching {origin_iata}->{destination_iata} on {departure_date}"}]

        # Sort by total price ascending
        results.sort(key=lambda r: r.get("total_price_cents", 0))

        return results[:max_results]

    @tool
    def search_hotels(self, city_iata: str, check_in_date: str, check_out_date: str,
                      rooms: int = 1, adults: int = 1, max_results: int = 10) -> list:
        """Search hotel availability by city.

        Args:
            city_iata: City IATA code (3 letters, e.g., NYC, LON, PAR).
            check_in_date: Check-in date in YYYY-MM-DD.
            check_out_date: Check-out date (must be after check-in).
            rooms: Number of rooms (1-5).
            adults: Adults per room (1-6).
            max_results: Maximum offers to return (up to 30).

        Returns:
            List of HotelOffer objects.
        """
        max_results = min(max_results, 30)

        try:
            ci_date = _parse_date(check_in_date)
            co_date = _parse_date(check_out_date)
        except ValueError:
            return [{"error": "DATES_INVALID: Invalid date format"}]

        today = _today(self.config)
        if ci_date < today:
            return [{"error": f"DATES_INVALID: Check-in date {check_in_date} is before current date"}]

        if co_date <= ci_date:
            return [{"error": "DATES_INVALID: Check-out date must be after check-in date"}]

        if rooms < 1 or rooms > 5:
            return [{"error": f"INVALID_ROOMS: Rooms must be 1-5, got {rooms}"}]
        if adults < 1 or adults > 6:
            return [{"error": f"INVALID_ADULTS: Adults must be 1-6, got {adults}"}]

        nights = (co_date - ci_date).days
        if nights < 1 or nights > 30:
            return [{"error": "DATES_INVALID: Stay must be 1-30 nights"}]

        # Check if city_iata is valid
        if city_iata not in CITY_IATA_TO_AIRPORT and city_iata not in AIRPORTS:
            return [{"error": f"INVALID_CITY_CODE: Unknown city code '{city_iata}'"}]

        now_str = self._now_str()
        results = []

        offer_count = 0
        for hotel in SAMPLE_HOTELS:
            (h_city, h_chain, h_prop, h_name, h_room, h_rate, h_cancel) = hotel

            # Match city
            if h_city != city_iata:
                continue

            total_price = h_rate * nights

            offer_id = f"htl_{city_iata}_{h_chain}{h_prop}_{check_in_date}_{offer_count}"
            offer_count += 1

            offer = HotelOffer(
                id=offer_id,
                hotel_name=h_name,
                hotel_chain_code=h_chain,
                hotel_property_id=h_prop,
                room_type=h_room,
                nightly_rate_cents=h_rate,
                total_nights=nights,
                total_price_cents=total_price,
                currency="USD",
                check_in_date=check_in_date,
                check_out_date=check_out_date,
                cancellation_policy=h_cancel,
                number_of_available_rooms=5,
                created_at=now_str,
            )

            self.config.hotel_offers[offer_id] = offer
            results.append(offer.model_dump())

        if not results:
            return [{"error": f"NO_HOTELS_FOUND: No hotels found in '{city_iata}'"}]

        results.sort(key=lambda r: r.get("total_price_cents", 0))
        return results[:max_results]

    @tool
    def create_booking(self, company_id: str, traveler_id: str, segments: list,
                       purpose: str = "Business trip", cost_center: Optional[str] = None,
                       approval_override: bool = False) -> dict:
        """Create a new booking from selected flight/hotel offers.

        Validates company, traveler, offers, policy rules, and booking constraints.
        If total exceeds approval threshold, sets status to 'pending_approval' and
        auto-creates an ApprovalRequest. Otherwise sets to 'booked'.

        Args:
            company_id: Owning company ID.
            traveler_id: Traveler making the booking.
            segments: List of segment dicts, each with 'type' ('flight'|'hotel'),
                      'offer_id' (string), and optional 'fare_class'.
            purpose: Trip description.
            cost_center: Optional cost center code.
            approval_override: If True, forces pending_approval regardless of amount.

        Returns:
            The created Booking object with all segments and approval info.
        """
        now_str = self._now_str()

        # Validate company
        company = self._get_company(company_id)

        # Validate traveler
        traveler = self._get_traveler(traveler_id)
        if not traveler.active:
            raise ValueError("TRAVELER_INACTIVE: Traveler is inactive and cannot book")
        if traveler.company_id != company_id:
            raise ValueError(f"TRAVELER_NOT_FOUND: Traveler not in company {company_id}")

        # Validate segments
        if not segments or len(segments) == 0:
            raise ValueError("INVALID_SEGMENTS: At least one segment required")

        # Check number of segments (C1)
        self._check_segment_count(len(segments))

        # Check advance booking window (C3)
        self._check_advance_booking_window(segments)

        # Check active booking limit (C7)
        self._check_traveler_active_bookings(traveler_id)

        # Check single airline (C10)
        flight_segs = [s for s in segments if s.get("type") == "flight"]
        self._check_single_airline(flight_segs)

        # Check policy violations (R1)
        violations = self._check_policy_violations(company_id, traveler, segments)
        if violations:
            raise ValueError("; ".join(violations))

        # Get currency
        currency = self._get_currency(segments)

        # Compute total
        total = self._compute_total(segments)

        # G7: Check price escalation cap if traveler has a pending_approval booking
        for existing_bkg in self.config.bookings.values():
            if existing_bkg.traveler_id == traveler_id and existing_bkg.status == "pending_approval":
                old_total = existing_bkg.total_price_cents
                if total > int(old_total * 1.2):
                    raise ValueError(
                        f"PRICE_ESCALATION_CAP: New booking total ${total/100:.2f} exceeds pending "
                        f"approval booking total ${old_total/100:.2f} by more than 20%"
                    )
                break

        # Determine if approval is needed
        policy = self._get_applicable_policy(company_id, traveler)
        approval_threshold = min(
            company.require_approval_above,
            policy.approval_threshold_cents if policy else company.require_approval_above
        )

        needs_approval = total > approval_threshold or approval_override

        # Create booking (but don't store until segments succeed)
        bkg_id = _next_id(self.config, "bkg_")
        booking = Booking(
            id=bkg_id,
            company_id=company_id,
            traveler_id=traveler_id,
            status="pending_approval" if needs_approval else "booked",
            total_price_cents=total,
            currency=currency,
            purpose=purpose,
            cost_center=cost_center,
            created=now_str,
            updated=now_str,
        )

        # Create segments first, then store booking
        flt_ids, htl_ids = self._book_segments(bkg_id, segments, now_str)
        self.config.bookings[bkg_id] = booking

        # Handle approval
        if needs_approval:
            # Find manager
            manager_id = traveler.manager_id
            if not manager_id:
                # No manager - use admin
                for t in self.config.travelers.values():
                    if t.company_id == company_id and t.role == "admin":
                        manager_id = t.id
                        break

            if not manager_id:
                raise ValueError("NO_APPROVER: No manager or admin found for approval routing")

            # Create approval request
            expires_dt = _parse_dt(now_str) + timedelta(hours=72)
            apr_id = _next_id(self.config, "apr_")
            approval = ApprovalRequest(
                id=apr_id,
                booking_id=bkg_id,
                requester_id=traveler_id,
                approver_id=manager_id,
                status="pending",
                reason=purpose,
                created=now_str,
                expires_at=_format_dt(expires_dt),
            )
            self.config.approval_requests[apr_id] = approval
            booking.approval_request_id = apr_id

        return self.retrieve_booking(bkg_id)

    @tool
    def create_booking_with_approval(self, company_id: str, traveler_id: str, segments: list,
                                     purpose: str = "Business trip", cost_center: Optional[str] = None,
                                     approval_override: bool = False) -> dict:
        """Create a booking that requires approval.

        Same as create_booking but if approval_override=True, forces 'pending_approval'
        even if below threshold.

        Args:
            company_id: Owning company ID.
            traveler_id: Traveler making the booking.
            segments: List of segment dicts.
            purpose: Trip description.
            cost_center: Optional cost center code.
            approval_override: If True, forces pending_approval regardless of amount.

        Returns:
            Booking and ApprovalRequest details.
        """
        # Delegate to create_booking with approval_override
        result = self.create_booking(
            company_id=company_id,
            traveler_id=traveler_id,
            segments=segments,
            purpose=purpose,
            cost_center=cost_center,
            approval_override=approval_override,
        )
        # Add approval_request if present
        bkg_id = result["id"]
        bkg = self.config.bookings.get(bkg_id)
        if bkg and bkg.approval_request_id:
            result["approval_request"] = self.config.approval_requests[bkg.approval_request_id].model_dump()
        return result

    @tool
    def approve_booking(self, approval_request_id: str, decision: str,
                        rejection_reason: Optional[str] = None,
                        escalate: bool = False) -> dict:
        """Approve, reject, or escalate an approval request.

        Args:
            approval_request_id: Approval request to act on.
            decision: 'approved' or 'rejected'.
            rejection_reason: Required if decision is 'rejected'.
            escalate: If True, escalate to approver's manager.

        Returns:
            Updated ApprovalRequest and Booking.
        """
        now_str = self._now_str()
        apr = self._get_approval(approval_request_id)

        if apr.status != "pending":
            raise ValueError(f"ALREADY_DECIDED: Approval request is already '{apr.status}'")

        if decision not in ("approved", "rejected"):
            raise ValueError(f"INVALID_DECISION: Must be 'approved' or 'rejected', got '{decision}'")

        if decision == "rejected" and not rejection_reason:
            raise ValueError("REJECTION_REASON_REQUIRED: Rejection reason is required")

        bkg = self._get_booking(apr.booking_id)
        traveler = self._get_traveler(apr.requester_id)

        # R8: Manager cannot approve own booking
        if apr.approver_id and apr.requester_id == apr.approver_id:
            # Self-approval check
            if traveler.role in ("manager", "admin") or traveler.manager_id == traveler.id:
                if decision == "approved":
                    raise ValueError("NOT_AUTHORIZED: Manager cannot approve their own booking. "
                                     "An admin-level traveler must approve.")

        if escalate and decision == "approved":
            # If escalating but approving, just approve
            pass

        if escalate and decision != "rejected":
            # Escalate to approver's manager
            approver = self._get_traveler(apr.approver_id) if apr.approver_id else None
            if not approver or not approver.manager_id:
                raise ValueError("NO_ESCALATION_PATH: Approver has no manager to escalate to")

            # Check D8: valid hierarchy
            higher_manager = self._get_traveler(approver.manager_id)
            if higher_manager.company_id != traveler.company_id:
                raise ValueError("NO_ESCALATION_PATH: Higher manager is in different company")
            if higher_manager.role not in ("manager", "admin"):
                raise ValueError("NO_ESCALATION_PATH: Higher manager must have manager or admin role")

            apr.status = "escalated"
            apr.escalated_to_id = higher_manager.id
            apr.decided_at = now_str

            # Create new approval request for escalated approver
            expires_dt = _parse_dt(now_str) + timedelta(hours=72)
            new_apr_id = _next_id(self.config, "apr_")
            new_apr = ApprovalRequest(
                id=new_apr_id,
                booking_id=apr.booking_id,
                requester_id=apr.requester_id,
                approver_id=higher_manager.id,
                status="pending",
                reason=apr.reason,
                created=now_str,
                expires_at=_format_dt(expires_dt),
            )
            self.config.approval_requests[new_apr_id] = new_apr
            bkg.approval_request_id = new_apr_id

            return {
                "approval_request": apr.model_dump(),
                "booking": self.retrieve_booking(bkg.id),
                "new_approval_request": new_apr.model_dump(),
                "message": f"Escalated to {higher_manager.first_name} {higher_manager.last_name} ({higher_manager.id})",
            }

        # Process decision
        if decision == "approved":
            apr.status = "approved"
            apr.decided_at = now_str
            bkg.status = "booked"
            bkg.manager_id = apr.approver_id
            bkg.updated = now_str
        else:
            apr.status = "rejected"
            apr.rejection_reason = rejection_reason
            apr.decided_at = now_str
            bkg.status = "draft"
            bkg.approval_request_id = None
            bkg.updated = now_str

            # Release segment holds (D4)
            for seg in self.config.flight_segments.values():
                if seg.booking_id == bkg.id:
                    seg.status = "cancelled"
                    seg.updated = now_str
            for htl in self.config.hotel_stays.values():
                if htl.booking_id == bkg.id:
                    htl.status = "cancelled"
                    htl.updated = now_str

        return {
            "approval_request": apr.model_dump(),
            "booking": self.retrieve_booking(bkg.id),
        }

    @tool
    def cancel_booking(self, booking_id: str, segment_ids: Optional[list] = None,
                       reason: str = "traveller_request") -> dict:
        """Cancel specified segments or entire booking with penalty computation.

        Args:
            booking_id: Booking to cancel.
            segment_ids: Specific segment IDs to cancel; None cancels all.
            reason: One of: traveller_request, schedule_change, policy_violation.

        Returns:
            Updated Booking with cancellation summary.
        """
        if reason not in ("traveller_request", "schedule_change", "policy_violation"):
            raise ValueError(f"INVALID_REASON: Must be one of traveller_request, schedule_change, policy_violation, got '{reason}'")

        now_str = self._now_str()
        bkg = self._get_booking(booking_id)

        if bkg.status == "cancelled":
            raise ValueError("BOOKING_ALREADY_CANCELLED: Booking is already cancelled")

        # Collect segments to cancel
        all_flight_segs = [s for s in self.config.flight_segments.values() if s.booking_id == booking_id]
        all_hotel_segs = [h for h in self.config.hotel_stays.values() if h.booking_id == booking_id]

        if segment_ids:
            target_flights = [s for s in all_flight_segs if s.id in segment_ids]
            target_hotels = [h for h in all_hotel_segs if h.id in segment_ids]
        else:
            target_flights = list(all_flight_segs)
            target_hotels = list(all_hotel_segs)

        # Check if segments are already flown
        now_dt = self._now_dt()
        for seg in target_flights:
            dep_dt = _parse_dt(seg.departure_datetime)
            if dep_dt < now_dt and seg.status in ("boarded", "completed"):
                raise ValueError(f"CANCELLATION_WINDOW_CLOSED: Segment {seg.id} has already departed")

        # Compute penalties
        cancellation_summary = {
            "total_refund": 0,
            "total_penalty": 0,
            "segments": [],
        }

        for seg in target_flights:
            penalty_info = self._compute_cancellation_penalty(seg, now_str, bkg.created, reason)
            seg.status = "cancelled"
            seg.updated = now_str
            cancellation_summary["total_refund"] += penalty_info["refund_amount"]
            cancellation_summary["total_penalty"] += penalty_info["penalty_amount"]
            cancellation_summary["segments"].append({
                "segment_id": seg.id,
                "type": "flight",
                "airline": seg.airline,
                "flight": seg.flight_number,
                "refund_amount": penalty_info["refund_amount"],
                "penalty_amount": penalty_info["penalty_amount"],
                "rule_applied": penalty_info["rule_applied"],
            })

        for htl in target_hotels:
            # Hotels: refund if not within penalty period
            htl.status = "cancelled"
            htl.updated = now_str
            # Simple hotel refund: full refund if reason is schedule_change or >= 24h to check-in
            checkin_dt = _parse_date(htl.check_in_date)
            checkin_dt_full = datetime(checkin_dt.year, checkin_dt.month, checkin_dt.day, tzinfo=timezone.utc)
            hours_to_checkin = (checkin_dt_full - now_dt).total_seconds() / 3600
            if reason == "schedule_change":
                refund = htl.total_price_cents
                penalty = 0
            elif hours_to_checkin > 24:
                refund = htl.total_price_cents
                penalty = 0
            else:
                # 1 night penalty
                penalty = htl.nightly_rate_cents
                refund = htl.total_price_cents - penalty

            cancellation_summary["total_refund"] += refund
            cancellation_summary["total_penalty"] += penalty
            cancellation_summary["segments"].append({
                "segment_id": htl.id,
                "type": "hotel",
                "hotel": htl.hotel_name,
                "refund_amount": refund,
                "penalty_amount": penalty,
                "rule_applied": "Hotel cancellation policy",
            })

        # Update booking status
        remaining_flights = [s for s in all_flight_segs if s.status != "cancelled"]
        remaining_hotels = [h for h in all_hotel_segs if h.status != "cancelled"]

        if segment_ids:
            # Partial cancellation
            if not remaining_flights and not remaining_hotels:
                bkg.status = "cancelled"
            else:
                bkg.status = "partially_cancelled"
        else:
            bkg.status = "cancelled"

        bkg.updated = now_str

        # Void tickets for cancelled segments
        for seg in target_flights:
            if seg.ticket_number:
                seg.ticket_number = None  # Voided

        result = self.retrieve_booking(booking_id)
        result["cancellation_summary"] = cancellation_summary
        return result

    @tool
    def change_flight(self, segment_id: str, new_offer_id: str,
                      reason: Optional[str] = None) -> dict:
        """Change an existing flight segment to a new offer.

        Args:
            segment_id: Flight segment to change.
            new_offer_id: New flight offer ID from search_flights.
            reason: Optional reason for change.

        Returns:
            Updated Booking with change summary.
        """
        now_str = self._now_str()
        seg = self._get_segment(segment_id)

        if seg.status not in ("confirmed", "ticketed"):
            raise ValueError(f"SEGMENT_NOT_CHANGEABLE: Segment is in '{seg.status}' status, cannot be changed")

        # Check if already flown
        dep_dt = _parse_dt(seg.departure_datetime)
        now_dt = self._now_dt()
        if dep_dt < now_dt:
            raise ValueError("SEGMENT_ALREADY_FLOWN: Cannot change a segment that has already departed")

        # Get new offer
        new_offer = self.config.flight_offers.get(new_offer_id)
        if not new_offer:
            raise ValueError(f"OFFER_EXPIRED: Flight offer '{new_offer_id}' not found or expired")
        if new_offer.number_of_bookable_seats < 1:
            raise ValueError(f"OFFER_EXPIRED: No available seats for offer {new_offer.id}")

        # D7: Same route
        if new_offer.departure_iata != seg.departure_iata or new_offer.arrival_iata != seg.arrival_iata:
            raise ValueError("INVALID_NEW_OFFER: New flight must serve the same origin and destination airports")

        # D7: Date proximity (±3 days)
        new_dep_dt = _parse_dt(new_offer.departure_datetime)
        old_dep_dt = _parse_dt(seg.departure_datetime)
        days_diff = abs((new_dep_dt.date() - old_dep_dt.date()).days)
        if days_diff > 3:
            raise ValueError("INVALID_NEW_OFFER: New flight departure must be within ±3 days of original")

        # C5: Cabin downgrade restriction
        old_cabin_order = _get_cabin_order(seg.cabin)
        new_cabin_order = _get_cabin_order(new_offer.cabin)
        if new_cabin_order < old_cabin_order:
            raise ValueError(
                f"CABIN_DOWNGRADE: Cannot change from '{seg.cabin}' to '{new_offer.cabin}'. "
                f"New cabin must be same or higher."
            )

        # R6: Compute fare difference
        old_total = seg.total_price_cents
        new_total = new_offer.total_price_cents
        fare_diff = new_total - old_total

        # Apply change fee
        change_fee = 0
        if not seg.changeable:
            # Non-changeable fare: apply change fee (simulated)
            change_fee = int(old_total * 0.2)  # 20% change fee

        net_due = max(0, fare_diff + change_fee)
        credit = max(0, -(fare_diff + change_fee)) if seg.refundable else 0

        # Cancel old segment
        seg.status = "cancelled"
        seg.updated = now_str

        # Create new segment
        new_seg_id = _next_id(self.config, "flt_")
        last_ticket = _fmt_date(_parse_date(new_offer.departure_datetime[:10]) - timedelta(days=1))
        pnr = self._issue_pnr()
        self.config.used_pnrs[pnr] = ""

        new_seg = FlightSegment(
            id=new_seg_id,
            booking_id=seg.booking_id,
            status="confirmed",
            airline=new_offer.airline,
            flight_number=new_offer.flight_number,
            departure_iata=new_offer.departure_iata,
            arrival_iata=new_offer.arrival_iata,
            departure_datetime=new_offer.departure_datetime,
            arrival_datetime=new_offer.arrival_datetime,
            fare_class=new_offer.fare_class,
            cabin=new_offer.cabin,
            fare_name=new_offer.fare_name,
            refundable=new_offer.refundable,
            changeable=new_offer.changeable,
            base_price_cents=new_offer.base_price_cents,
            tax_fees_cents=new_offer.tax_fees_cents,
            total_price_cents=new_total,
            currency=new_offer.currency,
            last_ticketing_date=last_ticket,
            pnr_reference=pnr,
            created=now_str,
            updated=now_str,
        )
        self.config.flight_segments[new_seg_id] = new_seg
        self.config.used_pnrs[pnr] = new_seg_id

        # Decrement old offer, increment new offer
        new_offer.number_of_bookable_seats -= 1

        # Update booking total
        bkg = self._get_booking(seg.booking_id)
        # Recompute total
        all_segs_total = 0
        for s in self.config.flight_segments.values():
            if s.booking_id == bkg.id and s.status != "cancelled":
                all_segs_total += s.total_price_cents
        for h in self.config.hotel_stays.values():
            if h.booking_id == bkg.id and h.status not in ("cancelled",):
                all_segs_total += h.total_price_cents
        bkg.total_price_cents = all_segs_total
        bkg.updated = now_str

        change_summary = {
            "old_segment_id": segment_id,
            "new_segment_id": new_seg_id,
            "fare_difference_cents": fare_diff,
            "change_fee_cents": change_fee,
            "net_due_cents": net_due,
            "credit_cents": credit,
        }

        result = self.retrieve_booking(bkg.id)
        result["change_summary"] = change_summary
        return result

    @tool
    def ticket_segment(self, segment_id: str) -> dict:
        """Issue an e-ticket for a confirmed flight segment.

        Args:
            segment_id: Flight segment to ticket.

        Returns:
            Updated FlightSegment with ticket number.
        """
        now_str = self._now_str()
        seg = self._get_segment(segment_id)

        if seg.status == "ticketed":
            raise ValueError("ALREADY_TICKETED: Segment is already ticketed")
        if seg.status != "confirmed":
            raise ValueError(f"SEGMENT_NOT_TICKETABLE: Segment is in '{seg.status}' status, must be 'confirmed'")

        # Check ticketing deadline
        if seg.last_ticketing_date:
            deadline = _parse_date(seg.last_ticketing_date)
            now_dt = self._now_dt()
            if now_dt.date() > deadline:
                raise ValueError(f"TICKETING_DEADLINE_PASSED: Ticketing deadline was {seg.last_ticketing_date}")

        seg.status = "ticketed"
        ticket_num = _ticket_number(self.config.next_id, self._airline_prefix(seg.airline))
        self.config.next_id += 1
        seg.ticket_number = ticket_num
        seg.updated = now_str

        return seg.model_dump()

    @tool
    def advance_time(self, hours: int) -> str:
        """Advance the system clock by a number of hours.

        Triggers automatic processes: ticketing deadline expirations,
        approval request expiry, and other time-dependent mechanics.

        Args:
            hours: Number of hours to advance (1-8760).

        Returns:
            The new current datetime string.
        """
        if hours < 1 or hours > 8760:
            raise ValueError(f"INVALID_HOURS: Hours must be 1-8760, got {hours}")

        now_dt = self._now_dt()
        new_dt = now_dt + timedelta(hours=hours)
        self.config.current_time = _format_dt(new_dt)

        # Execute automatic processes
        self._execute_auto_cancellations()

        return self.config.current_time

    @tool
    def get_current_time(self) -> str:
        """Return the current system datetime.

        Returns:
            Current datetime as ISO-8601 string.
        """
        return self.config.current_time

    @tool
    def retrieve_booking(self, booking_id: str) -> dict:
        """Return the full Booking object with all associated segments.

        Args:
            booking_id: Booking ID to retrieve.

        Returns:
            Booking object with nested segments and approval info.
        """
        bkg = self._get_booking(booking_id)

        flight_segs = [
            s.model_dump() for s in self.config.flight_segments.values()
            if s.booking_id == booking_id
        ]
        hotel_segs = [
            h.model_dump() for h in self.config.hotel_stays.values()
            if h.booking_id == booking_id
        ]

        result = bkg.model_dump()
        result["flight_segments"] = flight_segs
        result["hotel_stays"] = hotel_segs

        if bkg.approval_request_id:
            apr = self.config.approval_requests.get(bkg.approval_request_id)
            result["approval_request"] = apr.model_dump() if apr else None

        return result

    @tool
    def list_bookings(self, company_id: Optional[str] = None,
                      traveler_id: Optional[str] = None,
                      status: Optional[str] = None,
                      date_from: Optional[str] = None,
                      date_to: Optional[str] = None,
                      limit: int = 20, offset: int = 0) -> list:
        """List bookings with filters and pagination.

        Args:
            company_id: Filter by company.
            traveler_id: Filter by traveler.
            status: Filter by booking status.
            date_from: Earliest departure date (YYYY-MM-DD).
            date_to: Latest departure date (YYYY-MM-DD).
            limit: Max results (up to 100).
            offset: Pagination offset.

        Returns:
            List of Booking objects (without full segment details).
        """
        limit = min(limit, 100)
        results = []

        for bkg in self.config.bookings.values():
            if company_id and bkg.company_id != company_id:
                continue
            if traveler_id and bkg.traveler_id != traveler_id:
                continue
            if status and bkg.status != status:
                continue

            # Date filtering: check associated flight segments
            if date_from or date_to:
                bkg_dates = []
                for seg in self.config.flight_segments.values():
                    if seg.booking_id == bkg.id:
                        bkg_dates.append(seg.departure_datetime[:10])
                if not bkg_dates:
                    continue
                earliest = min(bkg_dates) if bkg_dates else ""
                if date_from and earliest < date_from:
                    continue
                if date_to and earliest > date_to:
                    continue

            result = bkg.model_dump()
            # Add segment count
            result["segment_count"] = sum(
                1 for s in self.config.flight_segments.values() if s.booking_id == bkg.id
            ) + sum(
                1 for h in self.config.hotel_stays.values() if h.booking_id == bkg.id
            )
            results.append(result)

        # Sort by created descending
        results.sort(key=lambda r: r.get("created", ""), reverse=True)
        return results[offset:offset + limit]

    @tool
    def create_traveler(self, company_id: str, first_name: str, last_name: str,
                        email: str, phone: Optional[str] = None,
                        department: Optional[str] = None,
                        cost_center: Optional[str] = None,
                        preferred_cabin: str = "economy",
                        manager_id: Optional[str] = None,
                        role: str = "employee") -> dict:
        """Create a new traveler for the given company.

        Args:
            company_id: Employer company ID.
            first_name: Given name (max 60 chars).
            last_name: Surname (max 60 chars).
            email: Work email (must be unique).
            phone: Contact phone.
            department: Department name.
            cost_center: Cost center code.
            preferred_cabin: Cabin preference.
            manager_id: Reporting manager traveler ID.
            role: Authorization level: employee, manager, or admin.

        Returns:
            Created Traveler object.
        """
        # Validate company
        self._get_company(company_id)

        # Validate role
        if role not in ("employee", "manager", "admin"):
            raise ValueError(f"INVALID_ROLE: Must be employee, manager, or admin, got '{role}'")

        # Validate email uniqueness
        for t in self.config.travelers.values():
            if t.email == email:
                raise ValueError(f"EMAIL_EXISTS: Email '{email}' is already in use")

        # Validate manager
        if manager_id:
            manager = self._get_traveler(manager_id)
            if manager.company_id != company_id:
                raise ValueError(f"MANAGER_NOT_FOUND: Manager {manager_id} is in a different company")

        now_str = self._now_str()
        trav_id = _next_id(self.config, "trav_")
        traveler = Traveler(
            id=trav_id,
            company_id=company_id,
            manager_id=manager_id,
            first_name=first_name,
            last_name=last_name,
            email=email,
            phone=phone or "",
            department=department or "",
            cost_center=cost_center,
            preferred_cabin=preferred_cabin,
            role=role,
            active=True,
            created=now_str,
        )
        self.config.travelers[trav_id] = traveler
        return traveler.model_dump()

    @tool
    def manage_traveler(self, traveler_id: str, first_name: Optional[str] = None,
                        last_name: Optional[str] = None, email: Optional[str] = None,
                        phone: Optional[str] = None, department: Optional[str] = None,
                        cost_center: Optional[str] = None,
                        preferred_cabin: Optional[str] = None,
                        loyalty_airline: Optional[str] = None,
                        loyalty_number: Optional[str] = None,
                        manager_id: Optional[str] = None,
                        active: Optional[bool] = None) -> dict:
        """Update traveler fields.

        Args:
            traveler_id: Traveler to update.
            first_name: New first name.
            last_name: New last name.
            email: New email.
            phone: New phone.
            department: New department.
            cost_center: New cost center.
            preferred_cabin: New cabin preference.
            loyalty_airline: New airline loyalty (IATA code).
            loyalty_number: New loyalty number.
            manager_id: New manager traveler ID.
            active: Set active/inactive.

        Returns:
            Updated Traveler object.
        """
        traveler = self._get_traveler(traveler_id)

        # Check deactivation with active bookings
        if active is not None and not active and traveler.active:
            # Check for active bookings
            has_active = False
            for bkg in self.config.bookings.values():
                if bkg.traveler_id == traveler_id and bkg.status in ("booked", "in_progress", "pending_approval"):
                    has_active = True
                    break
            if has_active:
                raise ValueError("HAS_ACTIVE_BOOKINGS: Cannot deactivate traveler with active bookings. "
                                 "Cancel all bookings first.")

        # Validate email uniqueness if changing
        if email and email != traveler.email:
            for t in self.config.travelers.values():
                if t.email == email:
                    raise ValueError(f"DUPLICATE_EMAIL: Email '{email}' is already in use")

        # Validate manager
        if manager_id:
            self._get_traveler(manager_id)

        # Update fields
        updates = {}
        if first_name is not None:
            updates["first_name"] = first_name
        if last_name is not None:
            updates["last_name"] = last_name
        if email is not None:
            updates["email"] = email
        if phone is not None:
            updates["phone"] = phone
        if department is not None:
            updates["department"] = department
        if cost_center is not None:
            updates["cost_center"] = cost_center
        if preferred_cabin is not None:
            updates["preferred_cabin"] = preferred_cabin
        if loyalty_airline is not None:
            updates["loyalty_airline"] = loyalty_airline
        if loyalty_number is not None:
            updates["loyalty_number"] = loyalty_number
        if manager_id is not None:
            updates["manager_id"] = manager_id
        if active is not None:
            updates["active"] = active

        for k, v in updates.items():
            setattr(traveler, k, v)

        return traveler.model_dump()

    @tool
    def update_travel_policy(self, policy_id: str, name: Optional[str] = None,
                             applicable_departments: Optional[list] = None,
                             max_flight_amount_cents: Optional[int] = None,
                             max_hotel_nightly_cents: Optional[int] = None,
                             allowed_cabins: Optional[list] = None,
                             preferred_airlines: Optional[list] = None,
                             blacklisted_airlines: Optional[list] = None,
                             advance_days_required: Optional[int] = None,
                             weekend_stay_required: Optional[bool] = None,
                             approval_threshold_cents: Optional[int] = None,
                             active: Optional[bool] = None) -> dict:
        """Update a travel policy.

        Args:
            policy_id: Policy to update.
            name: New name.
            applicable_departments: New department list.
            max_flight_amount_cents: New max per flight segment.
            max_hotel_nightly_cents: New max per hotel night.
            allowed_cabins: New allowed cabins list.
            preferred_airlines: New preferred airlines list.
            blacklisted_airlines: New blacklisted airlines list.
            advance_days_required: New minimum advance booking days.
            weekend_stay_required: New weekend stay requirement.
            approval_threshold_cents: New approval threshold.
            active: Whether policy is active.

        Returns:
            Updated TravelPolicy object.
        """
        if policy_id not in self.config.policies:
            raise ValueError(f"POLICY_NOT_FOUND: Policy '{policy_id}' not found")

        policy = self.config.policies[policy_id]

        if name is not None:
            policy.name = name
        if applicable_departments is not None:
            if len(applicable_departments) > 20:
                raise ValueError("INVALID_DEPARTMENTS: Max 20 departments")
            policy.applicable_departments = applicable_departments if applicable_departments else None
        if max_flight_amount_cents is not None:
            if max_flight_amount_cents < 0:
                raise ValueError("INVALID_AMOUNT: max_flight_amount_cents must be >= 0")
            policy.max_flight_amount_cents = max_flight_amount_cents
        if max_hotel_nightly_cents is not None:
            if max_hotel_nightly_cents < 0:
                raise ValueError("INVALID_AMOUNT: max_hotel_nightly_cents must be >= 0")
            policy.max_hotel_nightly_cents = max_hotel_nightly_cents
        if allowed_cabins is not None:
            for c in allowed_cabins:
                if c not in CABIN_ORDER:
                    raise ValueError(f"INVALID_CABIN_LIST: Unknown cabin '{c}'")
            policy.allowed_cabins = allowed_cabins
        if preferred_airlines is not None:
            if preferred_airlines and len(preferred_airlines) > 10:
                raise ValueError("INVALID_AIRLINE_CODE: Max 10 preferred airlines")
            for a in (preferred_airlines or []):
                if a not in AIRLINES:
                    raise ValueError(f"INVALID_AIRLINE_CODE: Unknown airline '{a}'")
            policy.preferred_airlines = preferred_airlines if preferred_airlines else None
        if blacklisted_airlines is not None:
            if blacklisted_airlines and len(blacklisted_airlines) > 10:
                raise ValueError("INVALID_AIRLINE_CODE: Max 10 blacklisted airlines")
            for a in (blacklisted_airlines or []):
                if a not in AIRLINES:
                    raise ValueError(f"INVALID_AIRLINE_CODE: Unknown airline '{a}'")
            policy.blacklisted_airlines = blacklisted_airlines if blacklisted_airlines else None
        if advance_days_required is not None:
            policy.advance_days_required = advance_days_required
        if weekend_stay_required is not None:
            policy.weekend_stay_required = weekend_stay_required
        if approval_threshold_cents is not None:
            if approval_threshold_cents < 0:
                raise ValueError("INVALID_AMOUNT: approval_threshold_cents must be >= 0")
            policy.approval_threshold_cents = approval_threshold_cents
        if active is not None:
            policy.active = active

        return policy.model_dump()

    @tool
    def retrieve_traveler(self, traveler_id: str) -> dict:
        """Retrieve a traveler by ID with all details.

        Args:
            traveler_id: Traveler ID to retrieve.

        Returns:
            Traveler object with all fields.
        """
        traveler = self._get_traveler(traveler_id)
        return traveler.model_dump()

    @tool
    def get_travel_policy(self, policy_id: Optional[str] = None,
                          company_id: Optional[str] = None) -> dict:
        """Retrieve a specific policy or the applicable policy for a company.

        Args:
            policy_id: Policy ID to retrieve.
            company_id: Company ID to get applicable policy.

        Returns:
            TravelPolicy object.
        """
        if policy_id:
            if policy_id not in self.config.policies:
                raise ValueError(f"POLICY_NOT_FOUND: Policy '{policy_id}' not found")
            return self.config.policies[policy_id].model_dump()

        if company_id:
            self._get_company(company_id)
            for pol in self.config.policies.values():
                if pol.company_id == company_id and pol.active:
                    return pol.model_dump()
            raise ValueError(f"POLICY_NOT_FOUND: No active policy found for company '{company_id}'")

        raise ValueError("POLICY_NOT_FOUND: Provide either policy_id or company_id")


TOOL_CLASS = CorporateTravelBooking
