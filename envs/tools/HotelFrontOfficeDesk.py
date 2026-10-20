"""
Hotel Front Office / Property-Management Operations Desk.

Reproduces the Mews Public API object model: guest -> room -> reservation -> folio
-> invoice -> payment -> housekeeping lifecycle, with a simulated desk clock and
fully self-contained state.
"""

import re
from datetime import date, datetime, timedelta, timezone
from typing import Any, Dict, List, Optional, Union
from pydantic import BaseModel, Field, field_validator

from src.utils.decorator import tool

# --------------------------------------------------------------------------- #
# Money models
# --------------------------------------------------------------------------- #

class TaxValue(BaseModel):
    """A single VAT line within a money amount."""
    code: str = Field(..., description="VAT code")
    amount: float = Field(default=0.0, ge=0, description="Tax amount applied")


class Money(BaseModel):
    """Mews money envelope: currency, gross value, and tax breakdown."""
    currency: str = Field(default="USD", description="ISO 4217 currency code")
    gross_value: float = Field(default=0.0, ge=0, description="Gross amount including taxes")
    tax_values: List[TaxValue] = Field(default_factory=list, description="VAT lines")

    def inline(self) -> dict:
        return {
            "Currency": self.currency,
            "GrossValue": round(self.gross_value, 2),
            "TaxValues": [
                {"Code": t.code, "Amount": round(t.amount, 2)}
                for t in self.tax_values
            ],
        }


# --------------------------------------------------------------------------- #
# Reference data (closed vocabularies) -- constants
# --------------------------------------------------------------------------- #

BUSINESS_SEGMENTS = [
    "Leisure", "BusinessTransient", "Corporate", "Group", "AirlineCrew",
    "DayUse", "Complimentary", "Walkin", "Negotiated", "Package",
    "OnlineTravelAgency", "Wholesale",
]
ORDER_TYPES = [
    "RoomCharge", "Product", "Service", "Incidental", "Settlement",
    "Prepayment", "NoShowCharge", "CancellationFee", "Adjustment", "Deposit",
]
PAYMENT_TYPES = [
    "CreditCard", "Cash", "BankTransfer", "GiftVoucher", "DebitCard",
    "MobileWallet", "CompanyAccount", "TravelAgencyVoucher", "LoyaltyPoints",
    "Prepayment",
]
PRODUCT_CLASSIFICATIONS = [
    "Service", "Rental", "FoodAndBeverage", "Housekeeping", "Parking", "Spa",
    "Laundry", "Transportation",
]
RESOURCE_STATES = [
    "VacantClean", "VacantDirty", "OccupiedClean", "OccupiedDirty",
    "OutOfOrder", "OutOfService",
]
RESERVATION_STATES = [
    "Enabled", "Disabled", "CheckedIn", "CheckedOut", "Canceled", "NoShow",
]
INVOICE_STATES = ["Opened", "Issued", "Paid", "Voided"]
BOOKING_SOURCES = [
    "Direct", "OnlineTravelAgency", "TravelAgent", "Corporate", "Phone",
    "Walkin", "GDS", "Group", "Airline",
]
TITLES = ["Mr", "Ms", "Mx"]
GENDERS = ["Male", "Female", "Unknown"]
DEADLINE_KINDS = [
    "Arrival", "Departure", "NoShowWindow", "RateGroupExpiry", "InvoiceDue",
    "GroupBlockCutoff",
]

# --------------------------------------------------------------------------- #
# Date/time helpers (deterministic, no real clock)
# --------------------------------------------------------------------------- #

def _parse_datetime(value: str) -> datetime:
    """Parse an ISO-8601 UTC timestamp; default to UTC midnight on failure."""
    v = value.strip()
    if v.endswith("Z"):
        v = v[:-1] + "+00:00"
    try:
        return datetime.fromisoformat(v)
    except ValueError:
        # Bare date or unexpected format -> treat as midnight UTC
        try:
            return datetime.combine(date.fromisoformat(value), datetime.min.time(), tzinfo=timezone.utc)
        except ValueError:
            return datetime(1970, 1, 1, 0, 0, 0, tzinfo=timezone.utc)


def _parse_date(value: str) -> date:
    """Parse a bare ISO date (YYYY-MM-DD)."""
    try:
        return date.fromisoformat(value)
    except (ValueError, TypeError):
        raise ValueError(f"Invalid date: {value}")


def _today(config: "MainModel") -> date:
    return _parse_date(config.current_time[:10])


def _as_utc(dt: datetime) -> str:
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _iso_datetime(value: str) -> str:
    """Return a normalized ISO-8601 UTC string for a given value."""
    return _as_utc(_parse_datetime(value))


def _parse_datetime_strict(value: str) -> datetime:
    """Parse an ISO-8601 timestamp, raising on impossible calendar dates."""
    v = (value or "").strip()
    if not v:
        raise ValueError("Empty datetime")
    if v.endswith("Z"):
        v = v[:-1] + "+00:00"
    return datetime.fromisoformat(v)


def _add_days_utc(iso: str, days: int) -> str:
    return _as_utc(_parse_datetime(iso) + timedelta(days=days))


def _with_default_time(day: date, hhmm: str) -> datetime:
    hh, mm = (int(x) for x in hhmm.split(":"))
    return datetime(day.year, day.month, day.day, hh, mm, tzinfo=timezone.utc)


# --------------------------------------------------------------------------- #
# Database schema models
# --------------------------------------------------------------------------- #

class PropertyProfile(BaseModel):
    """Singleton configuration and clock for the entire property."""
    property_id: str = Field(default="a1b2c3d4-0000-4000-8000-000000000001", description="Hospitality hotel identity UUID")
    property_name: str = Field(default="The Grand Meridian Hotel", description="Display/legal name of the hotel")
    base_currency: str = Field(default="USD", description="ISO 4217 currency code for all money values")
    default_arrival_time: str = Field(default="15:00", description="Local HH:MM used to derive ArrivalUtc")
    default_departure_time: str = Field(default="11:00", description="Local HH:MM used to derive DepartureUtc")
    no_show_days: int = Field(default=1, ge=0, description="Days past arrival after which un-checked-in enabled reservation may be marked NoShow")
    policy_windows: Dict[str, Any] = Field(default_factory=lambda: {
        "invoice_due_days": 14,
        "rate_group_expiry_days": 30,
        "credit_hold_days": 3,
        "cancel_deadline_days": 1,
    }, description="Map of derived-clock parameters (invoice due days, rate expiry, credit hold, cancel deadline)")


class Customer(BaseModel):
    """Guest master record; required subject of every reservation."""
    customer_id: str = Field(..., description="UUID identifying the guest")
    firstname: str = Field(..., description="Guest first name; required")
    lastname: str = Field(..., description="Guest last name; required")
    title: Optional[str] = Field(default=None, description="Enum: Mr, Ms, Mx")
    gender: Optional[str] = Field(default=None, description="Enum: Male, Female, Unknown")
    birth_date: Optional[str] = Field(default=None, description="ISO-8601 date of birth; optional")
    nationality: Optional[str] = Field(default=None, description="ISO 3166 country code; optional")
    language: Optional[str] = Field(default=None, description="Language code; optional")
    company_id: Optional[str] = Field(default=None, description="UUID of linked company; optional")
    email: Optional[str] = Field(default=None, description="Email address; optional")
    phone: Optional[str] = Field(default=None, description="Phone number; optional")
    address: Optional[str] = Field(default=None, description="Postal address; optional")
    tax_identification_number: Optional[str] = Field(default=None, description="Tax ID; optional")
    created_utc: str = Field(..., description="ISO-8601 UTC timestamp of creation")
    updated_utc: str = Field(..., description="ISO-8601 UTC timestamp of last update")


class Company(BaseModel):
    """Corporate billing master; optional billing party on reservations, orders, invoices."""
    company_id: str = Field(..., description="UUID identifying the corporate account")
    name: str = Field(..., description="Display name")
    legal_name: str = Field(..., description="Legal entity name")
    registration_number: Optional[str] = Field(default=None, description="Company registration number")
    tax_identification_number: Optional[str] = Field(default=None, description="Tax ID")
    contact: Dict[str, Any] = Field(default_factory=dict, description="Contact details: email and phone")
    address: Optional[str] = Field(default=None, description="Postal address")
    created_utc: str = Field(..., description="ISO-8601 UTC timestamp of creation")
    updated_utc: str = Field(..., description="ISO-8601 UTC timestamp of last update")
    group_block_cutoff_utc: Optional[str] = Field(default=None, description="ISO-8601 UTC cutoff for group-block inventory release")


class ResourceCategory(BaseModel):
    """Room type master defining name, default rate, occupancy, and size."""
    resource_category_id: str = Field(..., description="UUID identifying the room type")
    name: str = Field(..., description="Display name (e.g. Standard, Deluxe)")
    short_name: str = Field(..., description="Abbreviated label")
    default_rate: Money = Field(..., description="Rack/default amount per night for the default rate group")
    max_occupancy: int = Field(..., ge=1, description="Maximum persons")
    size: int = Field(..., ge=0, description="Room size in square meters")
    color: str = Field(default="#CCCCCC", description="Front-desk board label color")


class Resource(BaseModel):
    """Physical room whose housekeeping state drives availability and turnover."""
    resource_id: str = Field(..., description="UUID identifying the physical room")
    name: str = Field(..., description="Room label (e.g. Room 204)")
    resource_category_id: str = Field(..., description="UUID link to its room type")
    status: str = Field(..., description="Enum: VacantClean, VacantDirty, OccupiedClean, OccupiedDirty, OutOfOrder, OutOfService")


class RateGroup(BaseModel):
    """Pricing rule set that determines the per-night amount of a reservation."""
    rate_group_id: str = Field(..., description="UUID identifying the rate group")
    name: str = Field(..., description="Display name (e.g. BAR Flexible, Corporate Net)")
    prices: Dict[str, Dict[str, float]] = Field(..., description="Per-category day-of-week price map: category_id -> { day_of_week -> money }")
    expiry_utc: Optional[str] = Field(default=None, description="ISO-8601 UTC timestamp after which new reservations priced at this group are blocked")
    enabled: bool = Field(default=True, description="Whether the rate group is active for new bookings")


class OrderItem(BaseModel):
    """Folio line within an Order detailing a charge's name, quantity, unit price, tax, and optional linked product."""
    order_item_id: str = Field(..., description="UUID identifying the item")
    name: str = Field(..., description="Item display name")
    notes: Optional[str] = Field(default=None, description="Free-text notes")
    unit_count: int = Field(default=1, ge=1, description="Quantity")
    unit_amount: Money = Field(..., description="Money: per-unit amount")
    amount: Money = Field(..., description="Money: unit_count x unit_amount")
    vat_code_id: Optional[str] = Field(default=None, description="UUID of the VAT code applied")
    order_product_id: Optional[str] = Field(default=None, description="UUID of the linked product when posted from the amenity catalog")


class Order(BaseModel):
    """Folio posting that attaches charges to a reservation and a billing party."""
    order_id: str = Field(..., description="UUID identifying the order")
    number: str = Field(..., description="Human order reference; auto-assigned")
    reservation_id: str = Field(..., description="UUID of the reservation the folio belongs to")
    customer_id: str = Field(..., description="UUID of the guest subject")
    company_id: Optional[str] = Field(default=None, description="UUID of the billing company; optional")
    state: str = Field(..., description="Enum: Enabled, Disabled")
    order_type: str = Field(..., description="Enum: RoomCharge, Product, Service, Incidental, Settlement, Prepayment, NoShowCharge, CancellationFee, Adjustment, Deposit")
    order_items: List[OrderItem] = Field(..., description="Array of OrderItem folio lines")
    amount: Money = Field(..., description="Money: sum of item amounts")
    notes: Optional[str] = Field(default=None, description="Free-text order notes")
    created_utc: str = Field(..., description="ISO-8601 UTC timestamp of creation")
    updated_utc: str = Field(..., description="ISO-8601 UTC timestamp of last update")


class Product(BaseModel):
    """Amenity catalog item that can be posted to a folio via an OrderItem reference."""
    product_id: str = Field(..., description="UUID identifying the product")
    name: str = Field(..., description="Display name")
    price: Money = Field(..., description="Money: price per unit")
    vat_code_id: Optional[str] = Field(default=None, description="UUID of the VAT code")
    classification: str = Field(..., description="Enum: Service, Rental, FoodAndBeverage, Housekeeping, Parking, Spa, Laundry, Transportation")
    enabled: bool = Field(default=True, description="Whether the product is active for posting")


class Reservation(BaseModel):
    """Core dated stay record; owns the guest, room type, rate, state machine, and computed amount."""
    reservation_id: str = Field(..., description="UUID identifying the reservation")
    number: str = Field(..., description="Human booking reference (e.g. CR-2026-0149); auto-assigned")
    customer_id: str = Field(..., description="UUID of the guest; required")
    company_id: Optional[str] = Field(default=None, description="UUID of corporate billing party; optional")
    business_segment_id: str = Field(..., description="UUID of the business segment classification")
    rate_group_id: str = Field(..., description="UUID of the rate group used to price the stay")
    state: str = Field(..., description="Enum: Enabled, Disabled, CheckedIn, CheckedOut, Canceled, NoShow")
    arrival_utc: str = Field(..., description="ISO-8601 UTC arrival timestamp")
    departure_utc: str = Field(..., description="ISO-8601 UTC departure timestamp")
    resource_category_id: str = Field(..., description="UUID of the requested room type")
    assigned_resource_id: Optional[str] = Field(default=None, description="UUID of the bound physical room; null until check-in")
    amount: Money = Field(..., description="Money: gross total computed as sum of rate group price per night over the stay")
    booking_source: str = Field(..., description="Enum: Direct, OnlineTravelAgency, TravelAgent, Corporate, Phone, Walkin, GDS, Group, Airline")
    external_reference: Optional[str] = Field(default=None, description="External booking reference; optional")
    accepted_conditions: bool = Field(default=True, description="Whether terms were accepted")
    note: Optional[str] = Field(default=None, description="Operator note; amendable while the reservation is open")
    locked_to_utc: Optional[str] = Field(default=None, description="ISO-8601 UTC timestamp of rate/travel-agency guarantee window")
    cancel_reason: Optional[str] = Field(default=None, description="Cancellation reason if canceled")
    created_utc: str = Field(..., description="ISO-8601 UTC timestamp of creation")
    updated_utc: str = Field(..., description="ISO-8601 UTC timestamp of last update")


class Invoice(BaseModel):
    """Billing document that aggregates folio order lines."""
    invoice_id: str = Field(..., description="UUID identifying the invoice")
    number: str = Field(..., description="Human invoice reference; auto-assigned")
    customer_id: Optional[str] = Field(default=None, description="UUID of the billed guest; present when no company")
    company_id: Optional[str] = Field(default=None, description="UUID of the billed company; present when billing a company")
    orders: List[str] = Field(default_factory=list, description="List of Order ids allocated to this invoice")
    state: str = Field(..., description="Enum: Opened, Issued, Paid, Voided")
    due_date_utc: Optional[str] = Field(default=None, description="ISO-8601 UTC due date")
    issue_date_utc: Optional[str] = Field(default=None, description="ISO-8601 UTC timestamp when the invoice was issued")
    total: Money = Field(..., description="Money: sum of allocated order amounts")
    amount_paid: Money = Field(..., description="Money: cumulative payment allocated to this invoice")
    remaining: Money = Field(..., description="Money: total minus amount_paid")
    billing_information: Dict[str, Any] = Field(default_factory=dict, description="On-the-road (guest) or company billing instructions")
    void_reason: Optional[str] = Field(default=None, description="Void reason if voided")
    created_utc: str = Field(..., description="ISO-8601 UTC timestamp of creation")
    updated_utc: str = Field(..., description="ISO-8601 UTC timestamp of last update")


class Payment(BaseModel):
    """Money received and allocated to one or more issued invoices; over-allocation becomes held credit."""
    payment_id: str = Field(..., description="UUID identifying the payment")
    number: str = Field(..., description="Human payment reference; auto-assigned")
    customer_id: Optional[str] = Field(default=None, description="UUID of the paying guest; present when no company")
    company_id: Optional[str] = Field(default=None, description="UUID of the paying company; present when billing a company")
    payment_type: str = Field(..., description="Enum: CreditCard, Cash, BankTransfer, GiftVoucher, DebitCard, MobileWallet, CompanyAccount, TravelAgencyVoucher, LoyaltyPoints, Prepayment")
    amount: Money = Field(..., description="Money: total received")
    allocated_to: List[Dict[str, Any]] = Field(default_factory=list, description="List of {invoice_id, amount} allocations")
    received_utc: str = Field(..., description="ISO-8601 UTC timestamp of receipt")
    created_utc: str = Field(..., description="ISO-8601 UTC timestamp of creation")
    updated_utc: str = Field(..., description="ISO-8601 UTC timestamp of last update")


class ReferenceEntry(BaseModel):
    """A single controlled-vocabulary entry with id, code, attributes, and terminal flag."""
    entry_id: str = Field(..., description="UUID identifying the entry")
    code: str = Field(..., description="Stable code/name")
    name: str = Field(..., description="Display name")
    attributes: Dict[str, Any] = Field(default_factory=dict, description="Additional attributes (e.g. VAT rate)")
    is_terminal: bool = Field(default=False, description="Whether the entry is a terminal state")


class MainModel(BaseModel):
    """Top-level scenario model holding the full hotel state."""
    current_time: str = Field(default="2026-05-05T08:00:00Z", description="Current time as an ISO-8601 string; runtime advances it")
    property_profile: PropertyProfile = Field(default_factory=PropertyProfile, description="Singleton property configuration and clock")
    customers: Dict[str, Customer] = Field(default_factory=dict, description="Guests, keyed by customer_id")
    companies: Dict[str, Company] = Field(default_factory=dict, description="Corporate billing accounts, keyed by company_id")
    resource_categories: Dict[str, ResourceCategory] = Field(default_factory=dict, description="Room types, keyed by resource_category_id")
    resources: Dict[str, Resource] = Field(default_factory=dict, description="Physical rooms, keyed by resource_id")
    rate_groups: Dict[str, RateGroup] = Field(default_factory=dict, description="Pricing rule sets, keyed by rate_group_id")
    reservations: Dict[str, Reservation] = Field(default_factory=dict, description="Stays, keyed by reservation_id")
    orders: Dict[str, Order] = Field(default_factory=dict, description="Folio postings, keyed by order_id")
    products: Dict[str, Product] = Field(default_factory=dict, description="Amenity catalog, keyed by product_id")
    invoices: Dict[str, Invoice] = Field(default_factory=dict, description="Billing documents, keyed by invoice_id")
    payments: Dict[str, Payment] = Field(default_factory=dict, description="Money received, keyed by payment_id")
    credits: Dict[str, float] = Field(default_factory=dict, description="Held customer/company credit, keyed by party id")
    reference_tables: Dict[str, List[ReferenceEntry]] = Field(default_factory=dict, description="Controlled vocabularies, keyed by table name")
    # ID counters
    reservation_seq: int = Field(default=1, ge=0, description="Next reservation number sequence")
    order_seq: int = Field(default=1, ge=0, description="Next order number sequence")
    invoice_seq: int = Field(default=1, ge=0, description="Next invoice number sequence")
    payment_seq: int = Field(default=1, ge=0, description="Next payment number sequence")


DATABASE_SCHEMA = [
    TaxValue, Money, PropertyProfile, Customer, Company, ResourceCategory,
    Resource, RateGroup, OrderItem, Order, Product, Reservation, Invoice,
    Payment, ReferenceEntry, MainModel,
]


# --------------------------------------------------------------------------- #
# Authoring policy
# --------------------------------------------------------------------------- #

AUTHORING_POLICY = {
    "seed": [
        "/property_profile",
        "/resource_categories",
        "/resources",
        "/rate_groups",
        "/products",
        "/reference_tables",
        "/companies",
        "/customers",
    ],
    "advance": [
        "/current_time",
    ],
    "protected": [
        "/property_profile/property_id",
        "/orders/*/order_id",
        "/orders/*/number",
        "/reservations/*/reservation_id",
        "/reservations/*/number",
        "/invoices/*/invoice_id",
        "/invoices/*/number",
        "/payments/*/payment_id",
        "/payments/*/number",
    ],
    "collections": {
        "/reservations": {"key": "reservation_id", "counter": "/reservation_seq"},
        "/orders": {"key": "order_id", "counter": "/order_seq", "counter_offset": 1},
        "/invoices": {"key": "invoice_id", "counter": "/invoice_seq", "counter_offset": 1},
        "/payments": {"key": "payment_id", "counter": "/payment_seq", "counter_offset": 1},
    },
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Validate domain invariants across authorial edits (raise ValueError otherwise)."""
    if mode not in ("seed", "advance"):
        raise ValueError(f"Unknown authoring mode: {mode}")
    # Advancing time must not mutate domain records.
    if mode == "advance":
        for key in ("customers", "companies", "resource_categories", "resources",
                    "rate_groups", "reservations", "orders", "products",
                    "invoices", "payments", "reference_tables", "credits"):
            if before.get(key) != after.get(key):
                raise ValueError(f"advance mode must not modify {key}")


# --------------------------------------------------------------------------- #
# Environment class
# --------------------------------------------------------------------------- #

class HotelFrontOfficeDesk:
    """A single-property hotel front-office and property-management operations desk."""

    def __init__(self, config: dict):
        """Initialize the environment; ALL state lives in self.config."""
        self.config = MainModel(**config)
        self._ensure_seeded()

    # ------------------------- helpers ------------------------------- #

    def _err(self, code: str, message: str, details: Optional[List[str]] = None) -> dict:
        return {"Errors": [{
            "Code": code,
            "Message": message,
            "Type": "Validation",
            "Details": details or [],
        }]}

    def _money(self, gross: float, vat_entries: Optional[List[Any]] = None) -> dict:
        """Build a Money envelope from gross and optional [(code, amount)] VAT."""
        tax_values = []
        for code, amount in (vat_entries or []):
            tax_values.append(TaxValue(code=code, amount=amount).model_dump())
        return Money(
            currency=self.config.property_profile.base_currency,
            gross_value=round(gross, 2),
            tax_values=tax_values,
        ).model_dump()

    def _money_obj(self, gross: float, vat_entries: Optional[List[Any]] = None) -> Money:
        tax_values = []
        for code, amount in (vat_entries or []):
            tax_values.append(TaxValue(code=code, amount=amount))
        return Money(
            currency=self.config.property_profile.base_currency,
            gross_value=round(gross, 2),
            tax_values=tax_values,
        )

    def _sum_money(self, amounts: List[Money]) -> Money:
        currency = self.config.property_profile.base_currency
        gross = sum(a.gross_value for a in amounts)
        tax_map: Dict[str, float] = {}
        for a in amounts:
            for t in a.tax_values:
                tax_map[t.code] = tax_map.get(t.code, 0.0) + t.amount
        return Money(
            currency=currency,
            gross_value=round(gross, 2),
            tax_values=[TaxValue(code=c, amount=round(v, 2)) for c, v in tax_map.items()],
        )

    def _tax_total(self, amount: float) -> List[Any]:
        """Given a room rate amount, split into net+gross VAT using the room VAT rate."""
        room_code = "VAT-22-ROOM"
        rate = self._vat_rate(room_code)
        if rate is None:
            return [(room_code, 0.0)]
        # Taxes collect: tax = amount * rate / (1 + rate)
        tax = amount * rate / (1.0 + rate)
        return [(room_code, round(tax, 2))]

    def _vat_rate(self, vat_code_id_or_name: str) -> Optional[float]:
        entries = self.config.reference_tables.get("vat_codes", [])
        for e in entries:
            if e.entry_id == vat_code_id_or_name or e.code == vat_code_id_or_name or e.name == vat_code_id_or_name:
                return e.attributes.get("rate")
        return None

    def _vat_id_for_code(self, code: str) -> Optional[str]:
        entries = self.config.reference_tables.get("vat_codes", [])
        for e in entries:
            if e.code == code or e.name == code:
                return e.entry_id
        return None

    def _nights(self, arrival_utc: str, departure_utc: str) -> int:
        a = _parse_date(arrival_utc[:10])
        d = _parse_date(departure_utc[:10])
        return (d - a).days

    def _reservation_amount(self, rate_group: RateGroup, category_id: str, arrival_utc: str, departure_utc: str) -> Money:
        """amount = sum(rate_group price for category per night)."""
        prices = rate_group.prices.get(category_id, {})
        # default to category default rate if no day-of-week pricing
        a = _parse_date(arrival_utc[:10])
        d = _parse_date(departure_utc[:10])
        gross = 0.0
        day = a
        cat_default = None
        rc = self.config.resource_categories.get(category_id)
        if rc is not None:
            cat_default = rc.default_rate.gross_value
        while day < d:
            dow = day.weekday()  # 0=Monday..6=Sunday
            price = prices.get(str(dow))
            if price is None:
                price = prices.get("default")
            if price is None:
                price = cat_default or 0.0
            gross += float(price)
            day += timedelta(days=1)
        return self._money_obj(gross, self._tax_total(gross))

    def _availability(self, category_id: str, arrival_utc: str, departure_utc: str,
                      excluded_reservation_id: Optional[str] = None) -> List[Resource]:
        """Free resources of the category over [arrival, departure) window, by id."""
        free = []
        for res in self.config.resources.values():
            if res.resource_category_id != category_id:
                continue
            if res.status not in ("VacantClean", "VacantDirty"):
                continue
            if self._resource_committed(res.resource_id, arrival_utc, departure_utc):
                continue
            free.append(res)
        # Unassigned Enabled/Disabled reservations of the category also consume inventory
        demand = sum(
            1 for r in self.config.reservations.values()
            if r.resource_category_id == category_id
            and r.state in ("Enabled", "Disabled")
            and r.assigned_resource_id is None
            and r.reservation_id != excluded_reservation_id
            and self._overlaps(r, arrival_utc, departure_utc)
        )
        return free[demand:]

    def _resource_committed(self, resource_id: str, arrival_utc: str, departure_utc: str) -> bool:
        """Whether a resource is committed by an overlapping Enabled/CheckedIn reservation."""
        for res in self.config.reservations.values():
            if res.assigned_resource_id != resource_id:
                continue
            if res.state not in ("Enabled", "CheckedIn"):
                continue
            # overlap: res.arrival < departure and res.departure > arrival
            if res.arrival_utc[:10] < departure_utc[:10] and res.departure_utc[:10] > arrival_utc[:10]:
                return True
        return False

    def _free_ids_for_category(self, category_id: str, arrival_utc: str, departure_utc: str,
                               excluded_reservation_id: Optional[str] = None) -> List[str]:
        return sorted(r.resource_id for r in self._availability(
            category_id, arrival_utc, departure_utc,
            excluded_reservation_id=excluded_reservation_id))

    def _order_allocated(self, order_id: str) -> Optional[Invoice]:
        for inv in self.config.invoices.values():
            if order_id in inv.orders and inv.state not in ("Voided",):
                return inv
        return None

    def _order_issued_allocated(self, order_id: str) -> Optional[Invoice]:
        for inv in self.config.invoices.values():
            if order_id in inv.orders and inv.state in ("Issued", "Paid"):
                return inv
        return None

    def _new_uuid(self, kind: str, i: int) -> str:
        """Deterministically derive a UUID-like id from a stable seed."""
        # Build 32 hex chars from a stable source, avoiding object/hash dependence.
        seed = (f"{kind}-{i}-{self.config.property_profile.property_id}").encode("utf-8")
        # Use a simple deterministic expansion.
        hexchars = "0123456789abcdef"
        import hashlib
        h = hashlib.sha256(seed).hexdigest()[:32]
        return f"{h[0:8]}-{h[8:12]}-4{h[13:16]}-{h[16:20]}-{h[20:32]}"

    def _next_id(self, collection: Dict[str, Any], kind: str) -> str:
        i = 0
        while True:
            candidate = self._new_uuid(kind, i)
            if candidate not in collection:
                return candidate
            i += 1

    def _next_number(self, prefix: str, seq_attr: str, year: int) -> str:
        current = getattr(self.config, seq_attr)
        number = f"{prefix}-{year}-{current:04d}"
        setattr(self.config, seq_attr, current + 1)
        return number

    def _utc_now(self) -> str:
        return _as_utc(_parse_datetime(self.config.current_time))

    def _today_iso(self) -> str:
        return self.config.current_time[:10]

    def _days_between(self, from_utc: str, to_date: date) -> int:
        from_date = _parse_date(from_utc[:10])
        return (to_date - from_date).days

    def _overlaps(self, res: Reservation, arrival_utc: str, departure_utc: str) -> bool:
        return res.arrival_utc[:10] < departure_utc[:10] and res.departure_utc[:10] > arrival_utc[:10]

    def _deadline_status(self, due_utc: str, today: date) -> tuple:
        due_date = _parse_date(due_utc[:10])
        delta = (due_date - today).days
        if delta < 0:
            return delta, "Overdue"
        if delta == 0:
            return delta, "DueToday"
        return delta, "Pending"

    def _reservation_inline(self, res: Reservation, include_history: bool = False) -> dict:
        return {
            "Id": res.reservation_id,
            "Number": res.number,
            "CustomerId": res.customer_id,
            "CompanyId": res.company_id,
            "BusinessSegmentId": res.business_segment_id,
            "RateGroupId": res.rate_group_id,
            "State": res.state,
            "ArrivalUtc": res.arrival_utc,
            "DepartureUtc": res.departure_utc,
            "ResourceCategoryId": res.resource_category_id,
            "AssignedResourceId": res.assigned_resource_id,
            "Amount": res.amount.inline(),
            "BookingSource": res.booking_source,
            "ExternalReference": res.external_reference,
            "AcceptedConditions": res.accepted_conditions,
            "Note": res.note,
            "LockedToUtc": res.locked_to_utc,
            "CreatedUtc": res.created_utc,
            "UpdatedUtc": res.updated_utc,
        }

    def _order_inline(self, order: Order) -> dict:
        return {
            "Id": order.order_id,
            "Number": order.number,
            "ReservationId": order.reservation_id,
            "CustomerId": order.customer_id,
            "CompanyId": order.company_id,
            "State": order.state,
            "Type": order.order_type,
            "OrderItems": [
                {
                    "Id": it.order_item_id,
                    "Name": it.name,
                    "Notes": it.notes,
                    "UnitCount": it.unit_count,
                    "UnitAmount": it.unit_amount.inline(),
                    "Amount": it.amount.inline(),
                    "VatCodeId": it.vat_code_id,
                    "OrderProductId": it.order_product_id,
                }
                for it in order.order_items
            ],
            "Amount": order.amount.inline(),
            "Notes": order.notes,
            "CreatedUtc": order.created_utc,
            "UpdatedUtc": order.updated_utc,
        }

    def _invoice_inline(self, inv: Invoice) -> dict:
        return {
            "Id": inv.invoice_id,
            "Number": inv.number,
            "CustomerId": inv.customer_id,
            "CompanyId": inv.company_id,
            "State": inv.state,
            "Orders": inv.orders,
            "Total": inv.total.inline(),
            "AmountPaid": inv.amount_paid.inline(),
            "Remaining": inv.remaining.inline(),
            "DueDateUtc": inv.due_date_utc,
            "IssueDateUtc": inv.issue_date_utc,
            "CreatedUtc": inv.created_utc,
            "UpdatedUtc": inv.updated_utc,
        }

    def _customer_inline(self, cust: Customer) -> dict:
        return {
            "Id": cust.customer_id,
            "Firstname": cust.firstname,
            "Lastname": cust.lastname,
            "Title": cust.title,
            "Gender": cust.gender,
            "Nationality": cust.nationality,
            "Email": cust.email,
            "Phone": cust.phone,
            "CompanyId": cust.company_id,
            "Address": cust.address,
            "TaxIdentificationNumber": cust.tax_identification_number,
            "CreatedUtc": cust.created_utc,
            "UpdatedUtc": cust.updated_utc,
        }

    def _company_inline(self, comp: Company) -> dict:
        return {
            "Id": comp.company_id,
            "Name": comp.name,
            "LegalName": comp.legal_name,
            "RegistrationNumber": comp.registration_number,
            "TaxIdentificationNumber": comp.tax_identification_number,
            "Contact": comp.contact,
            "Address": comp.address,
            "CreatedUtc": comp.created_utc,
            "UpdatedUtc": comp.updated_utc,
        }

    # ------------------------- seeding ------------------------------- #

    def _ensure_seeded(self) -> None:
        """Seed the reference data, room types, rooms, rate groups, companies and a fixture guest."""
        cfg = self.config

        # Reference tables
        tables = self._build_reference_tables()
        if not cfg.reference_tables:
            cfg.reference_tables = tables

        # Resource categories
        if not cfg.resource_categories:
            self._seed_resource_categories()

        # Rate groups
        if not cfg.rate_groups:
            self._seed_rate_groups()

        # Resources
        if not cfg.resources:
            self._seed_resources()

        # Companies
        if not cfg.companies:
            self._seed_companies()

        # Products
        if not cfg.products:
            self._seed_products()

        # Fixture guest
        if not cfg.customers:
            now = self._utc_now()
            cust = Customer(
                customer_id=self._new_uuid("customer", 1),
                firstname="Ada",
                lastname="Lovelace",
                title="Ms",
                gender="Female",
                nationality="GB",
                language="en",
                email="ada.lovelace@example.com",
                phone="+44 20 7946 0958",
                address="12 Analytical Engine Lane, London",
                created_utc=now,
                updated_utc=now,
            )
            cfg.customers[cust.customer_id] = cust

    def _build_reference_tables(self) -> Dict[str, List[ReferenceEntry]]:
        cfg = self.config
        tables: Dict[str, List[ReferenceEntry]] = {}

        def seg_id(i): return self._new_uuid("segment", i)
        def ot_id(i): return self._new_uuid("ordertype", i)
        def pt_id(i): return self._new_uuid("paytype", i)
        def vat_id(i): return self._new_uuid("vat", i)
        def src_id(i): return self._new_uuid("source", i)
        def pc_id(i): return self._new_uuid("prodclass", i)
        def rs_id(i): return self._new_uuid("resstate", i)
        def rv_id(i): return self._new_uuid("reservstate", i)
        def is_id(i): return self._new_uuid("invstate", i)
        def title_id(i): return self._new_uuid("title", i)

        tables["business_segments"] = [
            ReferenceEntry(entry_id=seg_id(i), code=s, name=s, is_terminal=False)
            for i, s in enumerate(BUSINESS_SEGMENTS)
        ]
        tables["order_types"] = [
            ReferenceEntry(entry_id=ot_id(i), code=o, name=o, is_terminal=False)
            for i, o in enumerate(ORDER_TYPES)
        ]
        tables["payment_types"] = [
            ReferenceEntry(entry_id=pt_id(i), code=p, name=p, is_terminal=False)
            for i, p in enumerate(PAYMENT_TYPES)
        ]
        vat_defs = [
            ("VAT-19-OUT", 0.19),
            ("VAT-7-RED", 0.07),
            ("VAT-0-EXEMPT", 0.00),
            ("VAT-22-ROOM", 0.16),
        ]
        tables["vat_codes"] = [
            ReferenceEntry(entry_id=vat_id(i), code=c, name=c,
                           attributes={"rate": r, "currency": "USD"},
                           is_terminal=False)
            for i, (c, r) in enumerate(vat_defs)
        ]
        tables["booking_sources"] = [
            ReferenceEntry(entry_id=src_id(i), code=s, name=s, is_terminal=False)
            for i, s in enumerate(BOOKING_SOURCES)
        ]
        tables["product_classifications"] = [
            ReferenceEntry(entry_id=pc_id(i), code=p, name=p, is_terminal=False)
            for i, p in enumerate(PRODUCT_CLASSIFICATIONS)
        ]
        tables["reservation_states"] = [
            ReferenceEntry(entry_id=rv_id(i), code=s, name=s,
                           is_terminal=s in ("CheckedOut", "Canceled", "NoShow"))
            for i, s in enumerate(RESERVATION_STATES)
        ]
        tables["resource_states"] = [
            ReferenceEntry(entry_id=rs_id(i), code=s, name=s, is_terminal=False)
            for i, s in enumerate(RESOURCE_STATES)
        ]
        tables["invoice_states"] = [
            ReferenceEntry(entry_id=is_id(i), code=s, name=s, is_terminal=s == "Voided")
            for i, s in enumerate(INVOICE_STATES)
        ]
        tables["gender"] = [
            ReferenceEntry(entry_id=self._new_uuid("gender", i), code=g, name=g, is_terminal=False)
            for i, g in enumerate(GENDERS)
        ]
        tables["titles"] = [
            ReferenceEntry(entry_id=title_id(i), code=t, name=t, is_terminal=False)
            for i, t in enumerate(TITLES)
        ]
        # rate_groups reference -- expose enabled rate groups
        return tables

    def _seed_resource_categories(self) -> None:
        cfg = self.config
        defs = [
            ("Standard", "STD", 129.0, 2, 22, "#4C78A8"),
            ("Superior", "SUP", 169.0, 2, 26, "#59A14F"),
            ("Deluxe", "DLX", 219.0, 3, 30, "#F28E2B"),
            ("JuniorSuite", "JSU", 289.0, 3, 38, "#E15759"),
            ("ExecutiveSuite", "EXS", 419.0, 3, 48, "#B07AA1"),
            ("Family", "FAM", 259.0, 4, 40, "#FF9DA7"),
            ("Accessible", "ACC", 179.0, 2, 28, "#76B7B2"),
            ("Corner", "COR", 149.0, 2, 24, "#EDC948"),
        ]
        for i, (name, short, rate, occ, size, color) in enumerate(defs):
            cid = self._new_uuid("rcat", i)
            rate_obj = self._money_obj(rate, self._tax_total(rate))
            cfg.resource_categories[cid] = ResourceCategory(
                resource_category_id=cid,
                name=name,
                short_name=short,
                default_rate=rate_obj,
                max_occupancy=occ,
                size=size,
                color=color,
            )

    def _seed_rate_groups(self) -> None:
        cfg = self.config
        # Build price maps per category with day-of-week variation.
        base_rates = {
            name: rc.default_rate.gross_value
            for name, rc in cfg.resource_categories.items()
        }
        # Category id -> base price
        cat_base = {rcid: rc.default_rate.gross_value for rcid, rc in cfg.resource_categories.items()}

        def prices_for(mult: float) -> Dict[str, Dict[str, float]]:
            out = {}
            for cid, base in cat_base.items():
                dow_map = {}
                for dow in range(7):
                    factor = {4: 1.15, 5: 1.20, 6: 1.20}.get(dow, 1.0)  # Fri/Sat/Sun premium
                    dow_map[str(dow)] = round(base * mult * factor, 2)
                out[cid] = dow_map
            return out

        # BAR Flexible (mult 1.0), Corporate Net (mult 0.82), Non-ref (mult 0.9), OTA (0.92)
        groups = [
            ("BAR Flexible", 1.00, None, True),
            ("Corporate Net", 0.82, None, True),
            ("Non-Refundable", 0.90, None, True),
            ("OTA Standard", 0.92, None, True),
        ]
        expiry = _add_days_utc(cfg.current_time, cfg.property_profile.policy_windows.get("rate_group_expiry_days", 30))
        for i, (name, mult, exp, enabled) in enumerate(groups):
            gid = self._new_uuid("rategroup", i)
            cfg.rate_groups[gid] = RateGroup(
                rate_group_id=gid,
                name=name,
                prices=prices_for(mult),
                expiry_utc=expiry,
                enabled=enabled,
            )

    def _seed_resources(self) -> None:
        cfg = self.config
        cat_names = ["STD", "STD", "STD", "SUP", "SUP", "DLX", "DLX", "JSU", "EXS", "FAM", "ACC", "COR"]
        # map short_name -> category id
        short_to_id = {rc.short_name: rcid for rcid, rc in cfg.resource_categories.items()}
        resource_names = [
            "Room 101", "Room 102", "Room 103", "Room 201", "Room 202",
            "Room 301", "Room 302", "Suite 401", "Suite 501", "Room 601",
            "Room 701", "Room 801",
        ]
        statuses = [
            "VacantClean", "VacantDirty", "VacantClean", "VacantDirty", "VacantClean",
            "VacantClean", "VacantDirty", "VacantClean", "VacantClean", "VacantDirty",
            "VacantClean", "VacantClean",
        ]
        for i, (name, short, status) in enumerate(zip(resource_names, cat_names, statuses)):
            rid = self._new_uuid("resource", i)
            cfg.resources[rid] = Resource(
                resource_id=rid,
                name=name,
                resource_category_id=short_to_id[short],
                status=status,
            )

    def _seed_companies(self) -> None:
        cfg = self.config
        now = self._utc_now()
        comps = [
            ("Acme Corp", "Acme Corporation Ltd", "REG-1001", "GB123456789",
             {"email": "billing@acme.example", "phone": "+1 555 0100"}, "100 Corporate Plaza, New York, USA"),
            ("Industria GmbH", "Industria Verarbeitung GmbH", "REG-2002", "DE987654321",
             {"email": "ap@industria.example", "phone": "+49 30 555 0200"}, "1 Hauptstrasse, Berlin, Germany"),
            ("Nimbus Travel", "Nimbus Travel Group", "REG-3003", "US555555555",
             {"email": "accounts@nimbus.example", "phone": "+1 555 0300"}, "55 Skyline Dr, Chicago, USA"),
        ]
        for i, (name, legal, reg, tin, contact, addr) in enumerate(comps):
            cid = self._new_uuid("company", i)
            cfg.companies[cid] = Company(
                company_id=cid,
                name=name,
                legal_name=legal,
                registration_number=reg,
                tax_identification_number=tin,
                contact=contact,
                address=addr,
                created_utc=now,
                updated_utc=now,
            )

    def _seed_products(self) -> None:
        cfg = self.config
        vat_out_id = self._vat_id_for_code("VAT-19-OUT")
        vat_zero_id = self._vat_id_for_code("VAT-0-EXEMPT")
        vat_red_id = self._vat_id_for_code("VAT-7-RED")
        defs = [
            ("Continental Breakfast", 18.0, "FoodAndBeverage", vat_out_id),
            ("Full Breakfast", 28.0, "FoodAndBeverage", vat_out_id),
            ("Valet Parking (per day)", 35.0, "Parking", vat_zero_id),
            ("Spa Day Pass", 90.0, "Spa", vat_out_id),
            ("Laundry Service", 25.0, "Laundry", vat_out_id),
            ("Airport Transfer", 60.0, "Transportation", vat_out_id),
            ("Rollaway Bed (per night)", 30.0, "Housekeeping", vat_red_id),
            ("Minibar Credit", 20.0, "FoodAndBeverage", vat_out_id),
        ]
        for i, (name, price, cls, vat) in enumerate(defs):
            pid = self._new_uuid("product", i)
            if cls == "Parking":
                vat_entries = [(vat or "VAT-0-EXEMPT", 0.0)]
            else:
                vat_entries = self._tax_total_product(price, vat)
            cfg.products[pid] = Product(
                product_id=pid,
                name=name,
                price=self._money_obj(price, vat_entries),
                vat_code_id=vat,
                classification=cls,
                enabled=True,
            )

    def _tax_total_product(self, amount: float, vat_code_id):
        if vat_code_id is None:
            return []
        rate = self._vat_rate(vat_code_id)
        if rate is None or rate == 0.0:
            return [(self._vat_code_from_id(vat_code_id), 0.0)]
        tax = amount * rate / (1.0 + rate)
        return [(self._vat_code_from_id(vat_code_id), round(tax, 2))]

    def _vat_code_from_id(self, vat_code_id: str) -> str:
        entries = self.config.reference_tables.get("vat_codes", [])
        for e in entries:
            if e.entry_id == vat_code_id:
                return e.code
        return vat_code_id

    # ------------------------- tools ---------------------------------- #

    @tool
    def get_property_profile(self) -> dict:
        """Return the singleton PropertyProfile (identity, currency, times, no-show window, policy windows, today).

        Args:
            none.

        Returns:
            Dictionary with the PropertyProfile envelope.
        """
        p = self.config.property_profile
        return {"PropertyProfile": {
            "Id": p.property_id,
            "Name": p.property_name,
            "Currency": p.base_currency,
            "DefaultArrivalTime": p.default_arrival_time,
            "DefaultDepartureTime": p.default_departure_time,
            "NoShowWindowDays": p.no_show_days,
            "PolicyWindows": p.policy_windows,
            "Today": self._today_iso(),
        }}

    @tool
    def advance_time(self, days: int = 1) -> dict:
        """Advance the simulated desk clock forward by whole days, opening arrivals, departures and no-show windows.

        Args:
            days: Number of whole days to advance the clock.

        Returns:
            CurrentTime envelope.
        """
        if days < 1:
            return self._err("InvalidTimeAdvance", "days must be at least 1.")
        current = _parse_datetime(self.config.current_time)
        new_time = current + timedelta(days=days, hours=12)
        self.config.current_time = _as_utc(new_time)
        return {"CurrentTime": self._utc_now()}

    @tool
    def get_reference_data(self, table: str, filter: Optional[str] = None) -> dict:
        """Return a closed-vocabulary reference table for valid ids.

        Args:
            table: Reference table name (business_segments, order_types, payment_types, vat_codes, gender, titles, booking_sources, product_classifications, reservation_states, resource_states, invoice_states, rate_groups).
            filter: Optional substring filter on entry name/code.

        Returns:
            Table and Entries envelope.
        """
        tables = dict(self.config.reference_tables)
        if table == "rate_groups":
            # Build rate_groups reference dynamically from seeded rate groups
            entries = []
            for rg in self.config.rate_groups.values():
                entries.append(ReferenceEntry(
                    entry_id=rg.rate_group_id,
                    code=rg.name,
                    name=rg.name,
                    attributes={"enabled": rg.enabled, "expiry_utc": rg.expiry_utc},
                    is_terminal=False,
                ))
            tables["rate_groups"] = entries

        entries = tables.get(table)
        if entries is None:
            return self._err("ReferenceDataNotFound", "Unknown reference table.")
        result = []
        for e in entries:
            code = e.code or ""
            name = e.name or ""
            if filter and filter not in code and filter not in name:
                continue
            result.append({
                "Id": e.entry_id,
                "Code": e.code,
                "Name": e.name,
                "Attributes": e.attributes,
                "IsTerminal": e.is_terminal,
            })
        return {"Table": table, "Entries": result}

    @tool
    def list_customers(self, query: Optional[str] = None, nationality: Optional[str] = None,
                       limit: int = 20, cursor: Optional[str] = None) -> dict:
        """Discover guests by name/nationality.

        Args:
            query: Substring to match against firstname/lastname.
            nationality: ISO 3166 nationality code filter.
            limit: Maximum results to return.
            cursor: Pagination cursor from a previous call.

        Returns:
            Customers envelope with Cursor.
        """
        customers = sorted(self.config.customers.values(), key=lambda c: (c.lastname, c.firstname))
        matched = []
        for c in customers:
            if query and query.lower() not in (c.firstname + " " + c.lastname).lower():
                continue
            if nationality and c.nationality != nationality:
                continue
            matched.append(c)
        offset = 0
        if cursor:
            off_match = re.search(r'offset=(\d+)', cursor or "")
            if off_match:
                offset = int(off_match.group(1))
        limit = max(1, limit)
        page = matched[offset:offset + limit]
        result = [{
            "Id": c.customer_id,
            "Firstname": c.firstname,
            "Lastname": c.lastname,
            "Nationality": c.nationality,
            "Email": c.email,
            "Phone": c.phone,
        } for c in page]
        next_offset = offset + len(page)
        next_cursor = None
        if next_offset < len(matched):
            next_cursor = f"customers:offset={next_offset}"
        return {"Customers": result, "Cursor": next_cursor}

    @tool
    def get_customer(self, customer_id: str, include_history: bool = False) -> dict:
        """Read one guest master with linked reservations and past invoices.

        Args:
            customer_id: UUID of the customer.
            include_history: Whether to include linked reservations and invoices.

        Returns:
            Customer envelope.
        """
        cust = self.config.customers.get(customer_id)
        if cust is None:
            return self._err("CustomerNotFound", "Customer not found.")
        body = self._customer_inline(cust)
        if include_history:
            body["Reservations"] = [
                self._reservation_inline(r) for r in self.config.reservations.values()
                if r.customer_id == customer_id
            ]
            body["Invoices"] = [
                self._invoice_inline(inv) for inv in self.config.invoices.values()
                if inv.customer_id == customer_id
            ]
        return {"Customer": body}

    @tool
    def create_customer(self, firstname: str, lastname: str, title: Optional[str] = None,
                        gender: Optional[str] = None, nationality: Optional[str] = None,
                        email: Optional[str] = None, phone: Optional[str] = None,
                        company_id: Optional[str] = None, address: Optional[str] = None,
                        tax_identification_number: Optional[str] = None) -> dict:
        """Onboard a new guest.

        Args:
            firstname: Guest first name; required.
            lastname: Guest last name; required.
            title: Enum: Mr, Ms, Mx.
            gender: Enum: Male, Female, Unknown.
            nationality: ISO 3166 country code.
            email: Email address.
            phone: Phone number.
            company_id: UUID of linked company.
            address: Postal address.
            tax_identification_number: Tax ID.

        Returns:
            Created Customer envelope.
        """
        if not firstname or not lastname:
            return self._err("CustomerRequired", "Firstname and lastname are required.")
        if title is not None and title not in TITLES:
            return self._err("InvalidValue", f"Invalid title: {title}.")
        if gender is not None and gender not in GENDERS:
            return self._err("InvalidValue", f"Invalid gender: {gender}.")
        if company_id is not None and company_id not in self.config.companies:
            return self._err("CompanyNotFound", "Company not found.")
        now = self._utc_now()
        cid = self._next_id(self.config.customers, "customer")
        cust = Customer(
            customer_id=cid,
            firstname=firstname,
            lastname=lastname,
            title=title,
            gender=gender,
            nationality=nationality,
            email=email,
            phone=phone,
            company_id=company_id,
            address=address,
            tax_identification_number=tax_identification_number,
            created_utc=now,
            updated_utc=now,
        )
        self.config.customers[cid] = cust
        return {"Customer": self._customer_inline(cust)}

    @tool
    def list_companies(self, query: Optional[str] = None, limit: int = 20) -> dict:
        """Discover corporate billing accounts.

        Args:
            query: Substring to match against company name or legal name.
            limit: Maximum results to return.

        Returns:
            Companies envelope.
        """
        companies = sorted(self.config.companies.values(), key=lambda c: c.name)
        matched = []
        for c in companies:
            if query and query.lower() not in (c.name + " " + (c.legal_name or "")).lower():
                continue
            matched.append(c)
        result = [
            self._company_inline(c) for c in matched[:max(1, limit)]
        ]
        return {"Companies": result}

    @tool
    def list_products(self, classification: Optional[str] = None, limit: int = 20) -> dict:
        """Discover the amenity catalog.

        Args:
            classification: Filter by product classification enum.
            limit: Maximum results to return.

        Returns:
            Products envelope.
        """
        if classification is not None and classification not in PRODUCT_CLASSIFICATIONS:
            return self._err("InvalidValue", f"Invalid classification: {classification}.")
        products = sorted(self.config.products.values(), key=lambda p: p.name)
        matched = [p for p in products if classification is None or p.classification == classification]
        result = [{
            "Id": p.product_id,
            "Name": p.name,
            "Price": p.price.inline(),
            "VatCodeId": p.vat_code_id,
            "Classification": p.classification,
            "Enabled": p.enabled,
        } for p in matched[:max(1, limit)]]
        return {"Products": result}

    @tool
    def get_product(self, product_id: str) -> dict:
        """Read one amenity catalog item.

        Args:
            product_id: UUID of the product.

        Returns:
            Product envelope.
        """
        prod = self.config.products.get(product_id)
        if prod is None:
            return self._err("ProductNotFound", "Product not found.")
        return {"Product": {
            "Id": prod.product_id,
            "Name": prod.name,
            "Price": prod.price.inline(),
            "VatCodeId": prod.vat_code_id,
            "Classification": prod.classification,
            "Enabled": prod.enabled,
        }}

    @tool
    def update_company(self, company_id: str, group_block_cutoff_utc: Optional[str] = None) -> dict:
        """Amend a company's group-block cutoff deadline.

        Args:
            company_id: UUID of the company.
            group_block_cutoff_utc: ISO-8601 UTC cutoff; null clears it.

        Returns:
            Updated Company envelope.
        """
        comp = self.config.companies.get(company_id)
        if comp is None:
            return self._err("CompanyNotFound", "Company not found.")
        if group_block_cutoff_utc is not None:
            try:
                _parse_datetime_strict(group_block_cutoff_utc)
            except ValueError:
                return self._err("InvalidDateRange", "Invalid group-block cutoff.")
            comp.group_block_cutoff_utc = _iso_datetime(group_block_cutoff_utc)
        else:
            comp.group_block_cutoff_utc = None
        comp.updated_utc = self._utc_now()
        return {"Company": self._company_inline(comp)}

    @tool
    def get_availability(self, resource_category_id: str, arrival_date: str, departure_date: str) -> dict:
        """Compute room availability for a category over a date window.

        Args:
            resource_category_id: UUID of the room type.
            arrival_date: ISO-8601 date of arrival.
            departure_date: ISO-8601 date of departure.

        Returns:
            Availability envelope with counts and free resource ids.
        """
        if resource_category_id not in self.config.resource_categories:
            return self._err("ResourceCategoryNotFound", "Resource category not found.")
        try:
            a = _parse_date(arrival_date)
            d = _parse_date(departure_date)
        except ValueError as exc:
            return self._err("InvalidDateRange", str(exc))
        if d <= a:
            return self._err("InvalidDateRange", "Departure must be after arrival.")
        arrival_utc = _as_utc(_with_default_time(a, self.config.property_profile.default_arrival_time))
        departure_utc = _as_utc(_with_default_time(d, self.config.property_profile.default_departure_time))
        free = self._availability(resource_category_id, arrival_utc, departure_utc)
        total_resources = [r for r in self.config.resources.values()
                           if r.resource_category_id == resource_category_id]
        vacant = [r for r in total_resources if r.status in ("VacantClean", "VacantDirty")]
        occupied = [r for r in total_resources if r.status in ("OccupiedClean", "OccupiedDirty")]
        reserved = [r for r in total_resources
                    if r.status in ("OutOfOrder", "OutOfService")]
        return {"Availability": {
            "ResourceCategoryId": resource_category_id,
            "ArrivalDate": arrival_date,
            "DepartureDate": departure_date,
            "Vacant": len(free),
            "Occupied": len(occupied),
            "Reserved": len(reserved),
            "FreeResourceIds": [r.resource_id for r in free],
        }}

    @tool
    def list_resource_categories(self, limit: int = 20) -> dict:
        """List room types with id, name, default rate, and occupancy.

        Args:
            limit: Maximum results to return.

        Returns:
            ResourceCategories envelope.
        """
        cats = sorted(self.config.resource_categories.values(), key=lambda c: c.short_name)
        result = [{
            "Id": c.resource_category_id,
            "Name": c.name,
            "ShortName": c.short_name,
            "DefaultRate": c.default_rate.inline(),
            "MaxOccupancy": c.max_occupancy,
            "Size": c.size,
            "Color": c.color,
        } for c in cats[:max(1, limit)]]
        return {"ResourceCategories": result}

    @tool
    def get_resource(self, resource_id: str) -> dict:
        """Read one physical room including current state and linked active reservation.

        Args:
            resource_id: UUID of the room.

        Returns:
            Resource envelope with ActiveReservationId.
        """
        res = self.config.resources.get(resource_id)
        if res is None:
            return self._err("ResourceNotFound", "Resource not found.")
        active = None
        for r in self.config.reservations.values():
            if r.assigned_resource_id == resource_id and r.state in ("Enabled", "CheckedIn"):
                active = r.reservation_id
                break
        return {"Resource": {
            "Id": res.resource_id,
            "Name": res.name,
            "ResourceCategoryId": res.resource_category_id,
            "State": res.status,
            "ActiveReservationId": active,
        }}

    @tool
    def update_resource_status(self, resource_id: str, state: str, note: Optional[str] = None) -> dict:
        """Transition a room's housekeeping state through the cleaning/maintenance loop.

        Args:
            resource_id: UUID of the room.
            state: Target housekeeping state.
            note: Optional note.

        Returns:
            Updated Resource envelope.
        """
        res = self.config.resources.get(resource_id)
        if res is None:
            return self._err("ResourceNotFound", "Resource not found.")
        if state not in RESOURCE_STATES:
            return self._err("InvalidValue", f"Invalid resource state: {state}.")
        legal = self._legal_resource_transition(res.status, state)
        if not legal:
            return self._err("IllegalStateTransition",
                             "Illegal resource state transition.",
                             [f"Cannot transition {res.status} -> {state}."])
        res.status = state
        return {"Resource": {"Id": res.resource_id, "Name": res.name, "State": res.status}}

    def _legal_resource_transition(self, current: str, target: str) -> bool:
        if target in ("OutOfOrder", "OutOfService"):
            return True  # any -> maintenance
        if current in ("OutOfOrder", "OutOfService"):
            return target == "VacantDirty"
        if current == "VacantDirty":
            return target == "VacantClean"
        if current == "VacantClean" and target == "VacantDirty":
            return True  # inspector flags dirt
        if current == "OccupiedDirty":
            return target == "OccupiedClean"  # serviced in-house
        # Check-in/out occupied transitions are driven by check_in/check_out only
        return False

    @tool
    def create_reservation(self, customer_id: str, resource_category_id: str,
                           arrival_utc: str, departure_utc: str,
                           business_segment_id: str, rate_group_id: str,
                           booking_source: str,
                           company_id: Optional[str] = None,
                           external_reference: Optional[str] = None,
                           note: Optional[str] = None,
                           status: str = "Enabled") -> dict:
        """Book a stay: the core create that validates availability and rate, computes the amount.

        Args:
            customer_id: UUID of the guest.
            resource_category_id: UUID of the room type.
            arrival_utc: ISO-8601 UTC arrival timestamp.
            departure_utc: ISO-8601 UTC departure timestamp; after arrival.
            business_segment_id: UUID of business segment.
            rate_group_id: UUID of rate group.
            booking_source: Enum: Direct, OnlineTravelAgency, TravelAgent, Corporate, Phone, Walkin, GDS, Group, Airline.
            company_id: UUID of corporate billing party; optional.
            external_reference: External booking reference; optional.
            note: Operator note; optional.
            status: Initial state: Enabled or Disabled.

        Returns:
            Created Reservation envelope.
        """
        cust = self.config.customers.get(customer_id)
        if cust is None:
            return self._err("CustomerNotFound", "Customer not found.")
        if resource_category_id not in self.config.resource_categories:
            return self._err("ResourceCategoryNotFound", "Resource category not found.")
        seg = [e for e in self.config.reference_tables.get("business_segments", [])
               if e.entry_id == business_segment_id]
        if not seg:
            return self._err("InvalidBusinessSegment", "Business segment not found.")
        rg = self.config.rate_groups.get(rate_group_id)
        if rg is None:
            return self._err("RateGroupNotFound", "Rate group not found.")
        if not rg.enabled:
            return self._err("RateGroupDisabled", "Rate group is disabled.", [rg.name])
        if booking_source not in BOOKING_SOURCES:
            return self._err("InvalidValue", f"Invalid booking source: {booking_source}.")
        if status not in ("Enabled", "Disabled"):
            return self._err("InvalidValue", f"Invalid initial status: {status}.")
        if company_id is not None and company_id not in self.config.companies:
            return self._err("CompanyNotFound", "Company not found.")
        try:
            a = _parse_datetime_strict(arrival_utc).date()
            d = _parse_datetime_strict(departure_utc).date()
        except ValueError:
            return self._err("InvalidDateRange", "Invalid arrival or departure.")
        if d <= a or (d - a).days < 1:
            return self._err("InvalidDateRange", "Departure must be after arrival.")
        # rate-group expiry blocks
        today = _today(self.config)
        if rg.expiry_utc:
            exp_date = _parse_datetime(rg.expiry_utc).date()
            if exp_date < a:
                return self._err("RateGroupExpired",
                                 "Rate group has expired for this arrival.",
                                 [rg.name])
        # Cancel deadline: new reservations with arrival before cancel window are blocked
        cancel_deadline = self.config.property_profile.policy_windows.get("cancel_deadline_days", 1)
        if a < today:
            return self._err("ReservationCreateFailed",
                             "Reservation cannot be created for past arrival.",
                             [f"Arrival {arrival_utc} is in the past."])
        # normalize arrival/departure to property default times
        arrival_iso = _as_utc(_with_default_time(a, self.config.property_profile.default_arrival_time))
        departure_iso = _as_utc(_with_default_time(d, self.config.property_profile.default_departure_time))
        # availability check
        free = self._free_ids_for_category(resource_category_id, arrival_iso, departure_iso)
        if not free:
            return self._err("RoomUnavailable",
                             "No available resources for the specified dates.",
                             [f"No free {resource_category_id} from {arrival_iso} to {departure_iso}."])
        amount = self._reservation_amount(rg, resource_category_id, arrival_iso, departure_iso)
        now = self._utc_now()
        year = a.year
        rid = self._next_id(self.config.reservations, "reservation")
        number = self._next_number("CR", "reservation_seq", year)
        # locked_to window from rate/travel guarantee
        locked_to = _add_days_utc(arrival_iso,
                                  self.config.property_profile.policy_windows.get("credit_hold_days", 3))
        res = Reservation(
            reservation_id=rid,
            number=number,
            customer_id=customer_id,
            company_id=company_id,
            business_segment_id=business_segment_id,
            rate_group_id=rate_group_id,
            state=status,
            arrival_utc=arrival_iso,
            departure_utc=departure_iso,
            resource_category_id=resource_category_id,
            assigned_resource_id=None,
            amount=amount,
            booking_source=booking_source,
            external_reference=external_reference,
            accepted_conditions=True,
            note=note,
            locked_to_utc=locked_to,
            created_utc=now,
            updated_utc=now,
        )
        self.config.reservations[rid] = res
        return {"Reservation": self._reservation_inline(res)}

    @tool
    def get_reservation(self, reservation_id: str) -> dict:
        """Read one reservation with guest, room, rate, orders, and linked invoices.

        Args:
            reservation_id: UUID of the reservation.

        Returns:
            Reservation envelope with nested Customer, Resource, RateGroup, Orders, Invoices.
        """
        res = self.config.reservations.get(reservation_id)
        if res is None:
            return self._err("ReservationNotFound", "Reservation not found.")
        body = self._reservation_inline(res)
        cust = self.config.customers.get(res.customer_id)
        if cust:
            body["Customer"] = self._customer_inline(cust)
        if res.assigned_resource_id:
            asset = self.config.resources.get(res.assigned_resource_id)
            if asset:
                body["Resource"] = {
                    "Id": asset.resource_id,
                    "Name": asset.name,
                    "ResourceCategoryId": asset.resource_category_id,
                    "State": asset.status,
                }
        rg = self.config.rate_groups.get(res.rate_group_id)
        if rg:
            body["RateGroup"] = {"Id": rg.rate_group_id, "Name": rg.name}
        orders = [o for o in self.config.orders.values() if o.reservation_id == reservation_id]
        body["Orders"] = [self._order_inline(o) for o in orders]
        invs = [inv for inv in self.config.invoices.values()
                if any(o.order_id in inv.orders for o in orders) and inv.state != "Voided"]
        body["Invoices"] = [self._invoice_inline(inv) for inv in invs]
        return {"Reservation": body}

    @tool
    def list_reservations(self, state: Optional[str] = None, from_date: Optional[str] = None,
                          to_date: Optional[str] = None, business_segment_id: Optional[str] = None,
                          overdue_only: bool = False, limit: int = 20,
                          cursor: Optional[str] = None) -> dict:
        """Provide a work-queue read of stays by state, date, or business segment.

        Args:
            state: Filter by reservation state.
            from_date: ISO-8601 date; inclusive lower bound on arrival/departure.
            to_date: ISO-8601 date; inclusive upper bound on arrival/departure.
            business_segment_id: UUID of business segment to filter by.
            overdue_only: Filter to stays with obligations past due (no-show window or check-out).
            limit: Maximum results to return.
            cursor: Pagination cursor from a previous call.

        Returns:
            Reservations envelope with Cursor.
        """
        if state is not None and state not in RESERVATION_STATES:
            return self._err("InvalidValue", f"Invalid reservation state: {state}.")
        today = _today(self.config)
        matched = []
        for r in sorted(self.config.reservations.values(), key=lambda x: (x.number,)):
            if state and r.state != state:
                continue
            if from_date:
                fd = _parse_date(from_date)
                if r.arrival_utc[:10] < from_date and r.departure_utc[:10] < from_date:
                    continue
            if to_date:
                td = _parse_date(to_date)
                if r.arrival_utc[:10] > to_date and r.departure_utc[:10] > to_date:
                    continue
            if business_segment_id and r.business_segment_id != business_segment_id:
                continue
            if overdue_only:
                if not self._reservation_overdue(r, today):
                    continue
            matched.append(r)
        offset = 0
        if cursor:
            m = re.search(r'offset=(\d+)', cursor or "")
            if m:
                offset = int(m.group(1))
        limit = max(1, limit)
        page = matched[offset:offset + limit]
        result = [{
            "Id": r.reservation_id,
            "Number": r.number,
            "State": r.state,
            "ArrivalUtc": r.arrival_utc,
            "DepartureUtc": r.departure_utc,
            "Amount": r.amount.inline(),
        } for r in page]
        next_cursor = None
        if offset + len(page) < len(matched):
            next_cursor = f"reservations:offset={offset + len(page)}"
        return {"Reservations": result, "Cursor": next_cursor}

    def _reservation_overdue(self, res: Reservation, today: date) -> bool:
        arr = _parse_date(res.arrival_utc[:10])
        if res.state == "Enabled":
            # no-show window passed
            if today >= arr + timedelta(days=self.config.property_profile.no_show_days):
                return True
        if res.state == "CheckedIn":
            dep = _parse_date(res.departure_utc[:10])
            if today >= dep:
                return True
        return False

    @tool
    def update_reservation(self, reservation_id: str, arrival_utc: Optional[str] = None,
                           departure_utc: Optional[str] = None,
                           resource_category_id: Optional[str] = None,
                           rate_group_id: Optional[str] = None,
                           customer_id: Optional[str] = None,
                           company_id: Optional[str] = None,
                           note: Optional[str] = None,
                           status: Optional[str] = None) -> dict:
        """Amend open reservations: change dates, room type, rate group, occupant, notes, or status.

        Args:
            reservation_id: UUID of the reservation.
            arrival_utc: New arrival timestamp.
            departure_utc: New departure timestamp.
            resource_category_id: New room type id.
            rate_group_id: New rate group id.
            customer_id: New guest id.
            company_id: New company billing party id; null clears company billing.
            note: New operator note.
            status: New reservation status; Enabled or Disabled.

        Returns:
            Updated Reservation envelope.
        """
        res = self.config.reservations.get(reservation_id)
        if res is None:
            return self._err("ReservationNotFound", "Reservation not found.")
        if res.state not in ("Enabled", "Disabled"):
            return self._err("ReservationNotAmendable",
                             "Reservation is in a terminal state and cannot be amended.",
                             [res.state])
        if res.state == "CheckedIn":
            return self._err("ReservationNotAmendable",
                             "Checked-in reservation cannot change dates/room/rate.")
        if customer_id is not None and customer_id not in self.config.customers:
            return self._err("CustomerNotFound", "Customer not found.")
        if company_id is not None and company_id not in self.config.companies:
            return self._err("CompanyNotFound", "Company not found.")
        if resource_category_id is not None and resource_category_id not in self.config.resource_categories:
            return self._err("ResourceCategoryNotFound", "Resource category not found.")
        if status is not None and status not in ("Enabled", "Disabled"):
            return self._err("InvalidValue", "status must be Enabled or Disabled.")
        # resolve new values
        new_arr = res.arrival_utc if arrival_utc is None else arrival_utc
        new_dep = res.departure_utc if departure_utc is None else departure_utc
        new_cat = res.resource_category_id if resource_category_id is None else resource_category_id
        new_rg_id = res.rate_group_id if rate_group_id is None else rate_group_id
        try:
            a = _parse_datetime_strict(new_arr).date()
            d = _parse_datetime_strict(new_dep).date()
        except ValueError:
            return self._err("InvalidDateRange", "Invalid arrival or departure.")
        if d <= a:
            return self._err("InvalidDateRange", "Departure must be after arrival.")
        if new_arr != res.arrival_utc or new_dep != res.departure_utc:
            # normalize times
            new_arr_iso = _as_utc(_with_default_time(a, self.config.property_profile.default_arrival_time))
            new_dep_iso = _as_utc(_with_default_time(d, self.config.property_profile.default_departure_time))
        else:
            new_arr_iso = new_arr
            new_dep_iso = new_dep
        rg = self.config.rate_groups.get(new_rg_id)
        if rg is None:
            return self._err("RateGroupNotFound", "Rate group not found.")
        if not rg.enabled:
            return self._err("RateGroupDisabled", "Rate group is disabled.", [rg.name])
        if rg.expiry_utc:
            exp_date = _parse_datetime(rg.expiry_utc).date()
            if exp_date < a:
                return self._err("RateGroupExpired", "Rate group has expired for this arrival.", [rg.name])
        # re-validate availability if window or category changed
        date_changed = new_arr_iso != res.arrival_utc or new_dep_iso != res.departure_utc
        cat_changed = new_cat != res.resource_category_id
        if date_changed or cat_changed:
            free = self._free_ids_for_category(new_cat, new_arr_iso, new_dep_iso,
                                               excluded_reservation_id=reservation_id)
            if not free:
                return self._err("RoomUnavailable",
                                 "No available resources for the amended dates.")
        # recompute amount if dates, category, or rate group changed
        if date_changed or cat_changed or new_rg_id != res.rate_group_id:
            new_amount = self._reservation_amount(rg, new_cat, new_arr_iso, new_dep_iso)
            res.amount = new_amount
        if arrival_utc is not None:
            res.arrival_utc = new_arr_iso
        if departure_utc is not None:
            res.departure_utc = new_dep_iso
        if resource_category_id is not None:
            res.resource_category_id = new_cat
        if rate_group_id is not None:
            res.rate_group_id = new_rg_id
        if customer_id is not None:
            res.customer_id = customer_id
        if company_id is not None:
            res.company_id = company_id
        if note is not None:
            res.note = note
        if status is not None:
            res.state = status
        res.updated_utc = self._utc_now()
        return {"Reservation": self._reservation_inline(res)}

    @tool
    def cancel_reservation(self, reservation_id: str, reason: Optional[str] = None) -> dict:
        """Cancel an enabled reservation before or on arrival, releasing its room; terminal.

        Args:
            reservation_id: UUID of the reservation.
            reason: Free-text cancellation reason.

        Returns:
            Canceled Reservation envelope.
        """
        res = self.config.reservations.get(reservation_id)
        if res is None:
            return self._err("ReservationNotFound", "Reservation not found.")
        if res.state not in ("Enabled", "Disabled"):
            return self._err("CannotCancelReservation",
                             "Reservation cannot be canceled in its current state.",
                             [res.state])
        today = _today(self.config)
        arr = _parse_date(res.arrival_utc[:10])
        if today > arr:
            return self._err("CannotCancelReservation",
                             "Reservation arrival is in the past; use no-show.",
                             [f"Arrival {res.arrival_utc} passed."])
        res.state = "Canceled"
        res.cancel_reason = reason
        res.updated_utc = self._utc_now()
        return {"Reservation": {
            "Id": res.reservation_id,
            "Number": res.number,
            "State": res.state,
            "UpdatedUtc": res.updated_utc,
        }}

    @tool
    def mark_reservation_no_show(self, reservation_id: str, post_no_show_charge: bool = False) -> dict:
        """Mark an enabled reservation NoShow once the no-show window passed without check-in.

        Args:
            reservation_id: UUID of the reservation.
            post_no_show_charge: Whether to post a no-show charge to the folio.

        Returns:
            NoShow Reservation envelope.
        """
        res = self.config.reservations.get(reservation_id)
        if res is None:
            return self._err("ReservationNotFound", "Reservation not found.")
        if res.state == "CheckedIn":
            return self._err("NoShowWindowNotOpen",
                             "Reservation is already checked in.")
        if res.state != "Enabled":
            return self._err("NoShowWindowNotOpen",
                             "Reservation is not in an Enabled state.",
                             [res.state])
        today = _today(self.config)
        arr = _parse_date(res.arrival_utc[:10])
        window_open = today >= arr + timedelta(days=self.config.property_profile.no_show_days)
        if not window_open:
            return self._err("NoShowWindowNotOpen",
                             "No-show window has not opened for this reservation.",
                             [f"Opens {_as_utc(_with_default_time(arr + timedelta(days=self.config.property_profile.no_show_days), '00:00'))}."])
        if post_no_show_charge:
            charged = self._post_order_internal(
                reservation_id=res.reservation_id,
                order_type="NoShowCharge",
                customer_id=res.customer_id,
                company_id=res.company_id,
                order_items=[{"name": "No-show charge (first night)",
                              "unit_count": 1,
                              "unit_amount": res.amount.gross_value,
                              "vat_code_id": None}],
                public=False,
            )
            if "Errors" in charged:
                return charged
        res.state = "NoShow"
        res.updated_utc = self._utc_now()
        return {"Reservation": {
            "Id": res.reservation_id,
            "Number": res.number,
            "State": res.state,
            "UpdatedUtc": res.updated_utc,
        }}

    @tool
    def check_in_reservation(self, reservation_id: str, assigned_resource_id: str,
                             arrival_utc: Optional[str] = None) -> dict:
        """Bind an available room of the requested category and move the reservation to CheckedIn.

        Args:
            reservation_id: UUID of the reservation.
            assigned_resource_id: UUID of the physical room.
            arrival_utc: Overrides reservation arrival if different (walk-up adjustment).

        Returns:
            Reservation and Resource envelopes.
        """
        res = self.config.reservations.get(reservation_id)
        if res is None:
            return self._err("ReservationNotFound", "Reservation not found.")
        if res.state != "Enabled":
            return self._err("IllegalStateTransition",
                             "Only Enabled reservations can be checked in.",
                             [res.state])
        room = self.config.resources.get(assigned_resource_id)
        if room is None:
            return self._err("RoomUnavailable", "Room not found.")
        if room.resource_category_id != res.resource_category_id:
            return self._err("RoomUnavailable",
                             "Room category does not match the reservation.",
                             [room.name])
        if room.status not in ("VacantClean", "VacantDirty"):
            return self._err("RoomUnavailable",
                             "Room is not vacant for check-in.",
                             [room.status])
        if self._resource_committed(assigned_resource_id, res.arrival_utc, res.departure_utc):
            return self._err("RoomUnavailable",
                             "The specified room is not available for this reservation.",
                             [f"Room {assigned_resource_id} is committed or not free."])
        new_arr = res.arrival_utc if arrival_utc is None else arrival_utc
        try:
            na = _parse_datetime_strict(new_arr).date()
        except ValueError:
            return self._err("InvalidDateRange", "Invalid arrival override.")
        arr_iso = _as_utc(_with_default_time(na, self.config.property_profile.default_arrival_time))
        if arr_iso[:10] >= res.departure_utc[:10]:
            return self._err("InvalidDateRange", "Arrival must be before departure.")
        res.state = "CheckedIn"
        res.assigned_resource_id = assigned_resource_id
        if arrival_utc is not None:
            res.arrival_utc = arr_iso
        res.updated_utc = self._utc_now()
        room.status = "OccupiedClean"
        return {
            "Reservation": {
                "Id": res.reservation_id,
                "Number": res.number,
                "State": res.state,
                "AssignedResourceId": res.assigned_resource_id,
                "ArrivalUtc": res.arrival_utc,
                "DepartureUtc": res.departure_utc,
            },
            "Resource": {
                "Id": room.resource_id,
                "Name": room.name,
                "State": room.status,
            },
        }

    @tool
    def check_out_reservation(self, reservation_id: str, departure_utc: Optional[str] = None,
                              waive_balance: bool = False) -> dict:
        """Settle the stay, set the resource to VacantDirty, move the reservation to CheckedOut.

        Args:
            reservation_id: UUID of the reservation.
            departure_utc: Actual departure timestamp.
            waive_balance: Whether to waive an outstanding folio balance.

        Returns:
            Reservation and Resource envelopes.
        """
        res = self.config.reservations.get(reservation_id)
        if res is None:
            return self._err("ReservationNotFound", "Reservation not found.")
        if res.state != "CheckedIn":
            return self._err("IllegalStateTransition",
                             "Only CheckedIn reservations can be checked out.",
                             [res.state])
        today = _today(self.config)
        dep_date = _parse_date(res.departure_utc[:10])
        if today < dep_date:
            return self._err("DepartureNotDue",
                             "Departure date has not arrived.",
                             [res.departure_utc])
        new_dep = res.departure_utc if departure_utc is None else departure_utc
        try:
            nd = _parse_datetime_strict(new_dep).date()
        except ValueError:
            return self._err("InvalidDateRange", "Invalid departure.")
        if nd < _parse_date(res.arrival_utc[:10]):
            return self._err("InvalidDateRange", "Departure must not be before arrival.")
        # folio fully settled check
        outstanding = self._folio_outstanding(reservation_id)
        if outstanding > 0 and not waive_balance:
            return self._err("OutstandingBalance",
                             "Folio balance is not settled; pay or waive before check-out.",
                             [f"Outstanding {outstanding:.2f}."])
        dep_iso = _as_utc(_with_default_time(nd, self.config.property_profile.default_departure_time))
        res.state = "CheckedOut"
        res.departure_utc = dep_iso
        res.updated_utc = self._utc_now()
        room = self.config.resources.get(res.assigned_resource_id) if res.assigned_resource_id else None
        if room is not None:
            room.status = "VacantDirty"
        return {
            "Reservation": {
                "Id": res.reservation_id,
                "Number": res.number,
                "State": res.state,
                "DepartureUtc": res.departure_utc,
            },
            "Resource": {
                "Id": room.resource_id if room else None,
                "Name": room.name if room else None,
                "State": room.status if room else None,
            },
        }

    def _folio_outstanding(self, reservation_id: str) -> float:
        """Compute the total folio amount not yet paid (or voided) for a reservation."""
        total = 0.0
        for o in self.config.orders.values():
            if o.reservation_id != reservation_id:
                continue
            if o.state != "Enabled":
                continue
            total += o.amount.gross_value
        # subtract paid amounts on invoices for this reservation's orders
        paid = 0.0
        for o in self.config.orders.values():
            if o.reservation_id != reservation_id:
                continue
            inv = self._order_allocated(o.order_id)
            if inv is not None and inv.state in ("Issued", "Paid"):
                paid += inv.amount_paid.gross_value * (o.amount.gross_value / max(inv.total.gross_value, 0.0001)) if inv.total.gross_value else 0.0
        return max(total - paid, 0.0)

    @tool
    def post_order(self, reservation_id: str, order_type: str,
                   customer_id: Optional[str] = None, company_id: Optional[str] = None,
                   order_items: Optional[list] = None) -> dict:
        """Post a folio charge to a reservation, guest, or company.

        Args:
            reservation_id: UUID of the reservation the folio belongs to.
            order_type: Enum: RoomCharge, Product, Service, Incidental, Settlement, Prepayment, NoShowCharge, CancellationFee, Adjustment, Deposit.
            customer_id: UUID of billing guest; defaults to reservation customer if omitted.
            company_id: UUID of billing company; defaults to reservation company if omitted.
            order_items: Array of {name, unit_count, unit_amount, product_id?, vat_code_id}.

        Returns:
            Created Order envelope.
        """
        return self._post_order_internal(reservation_id, order_type, customer_id, company_id,
                                         order_items, public=True)

    def _post_order_internal(self, reservation_id: str, order_type: str,
                             customer_id: Optional[str], company_id: Optional[str],
                             order_items: Optional[list], public: bool = True) -> dict:
        res = self.config.reservations.get(reservation_id)
        if res is None:
            return self._err("ReservationNotFound", "Reservation not found.")
        if res.state in ("Disabled", "Canceled", "NoShow") and public:
            return self._err("OrderPostFailed",
                             "Cannot post to a disabled/canceled/no-show reservation.",
                             [res.state])
        if order_type not in ORDER_TYPES:
            return self._err("OrderPostFailed", f"Invalid order type: {order_type}.")
        # NoShowCharge can be posted to NoShow reservation (internal-only call passes public=False)
        if order_type == "NoShowCharge" and not public:
            pass
        items = order_items or []
        if not items:
            return self._err("OrderPostFailed", "At least one order item is required.")
        billing_customer = customer_id if customer_id is not None else res.customer_id
        billing_company = company_id if company_id is not None else res.company_id
        if billing_customer is not None and billing_customer not in self.config.customers:
            return self._err("CustomerNotFound", "Billing customer not found.")
        if billing_company is not None and billing_company not in self.config.companies:
            return self._err("CompanyNotFound", "Billing company not found.")
        # Validate items
        parsed = []
        for it in items:
            if not isinstance(it, dict):
                return self._err("OrderPostFailed", "Order items must be objects with name and unit_amount.")
            name = it.get("name")
            unit_count = it.get("unit_count", 1)
            unit_amount = it.get("unit_amount")
            product_id = it.get("product_id")
            vat_code_id = it.get("vat_code_id")
            if not name:
                return self._err("OrderPostFailed", "Order item name is required.")
            try:
                unit_count = int(unit_count)
            except (TypeError, ValueError):
                return self._err("OrderPostFailed", "unit_count must be a positive integer.")
            if unit_count < 1:
                return self._err("OrderPostFailed", "unit_count must be at least 1.")
            if isinstance(unit_amount, dict):
                gross = float(unit_amount.get("grossValue", unit_amount.get("gross_value", 0)))
            else:
                try:
                    gross = float(unit_amount)
                except (TypeError, ValueError):
                    return self._err("OrderPostFailed", "unit_amount must be a number or money dict.")
            if gross < 0:
                return self._err("OrderPostFailed", "unit_amount must be non-negative.")
            vat_id = vat_code_id
            if product_id is not None:
                prod = self.config.products.get(product_id)
                if prod is None:
                    return self._err("OrderPostFailed", f"Product {product_id} not found.")
                if not prod.enabled:
                    return self._err("OrderPostFailed", f"Product {prod.name} is disabled.")
                # use product's VAT if none specified and price from product if amount not given
                if vat_id is None:
                    vat_id = prod.vat_code_id
            if vat_id is not None:
                vat_ids = [e.entry_id for e in self.config.reference_tables.get("vat_codes", [])]
                vat_codes = [e.code for e in self.config.reference_tables.get("vat_codes", [])]
                if vat_id not in vat_ids and vat_id not in vat_codes:
                    return self._err("OrderPostFailed", f"Unknown VAT code: {vat_id}.")
                if vat_id in vat_codes:
                    vat_id = self._vat_id_for_code(vat_id)
            parsed.append({
                "name": name,
                "unit_count": unit_count,
                "gross": gross,
                "product_id": product_id,
                "vat_code_id": vat_id,
            })
        now = self._utc_now()
        oid = self._next_id(self.config.orders, "order")
        number = self._next_number("OR", "order_seq", _parse_date(now[:10]).year)
        sum_gross = 0.0
        tax_map: Dict[str, float] = {}
        item_records = []
        for p in parsed:
            item_gross = round(p["gross"] * p["unit_count"], 2)
            sum_gross += item_gross
            vat_rate = self._vat_rate(p["vat_code_id"]) if p["vat_code_id"] else None
            if vat_rate is not None and vat_rate > 0:
                tax = item_gross * vat_rate / (1.0 + vat_rate)
                code = self._vat_code_from_id(p["vat_code_id"]) if p["vat_code_id"] else "VAT-0-EXEMPT"
                tax_map[code] = tax_map.get(code, 0.0) + tax
            item_records.append(OrderItem(
                order_item_id=self._next_id({}, "orderitem"),
                name=p["name"],
                unit_count=p["unit_count"],
                unit_amount=Money(currency=self.config.property_profile.base_currency,
                                  gross_value=round(p["gross"], 2)),
                amount=Money(currency=self.config.property_profile.base_currency,
                             gross_value=item_gross),
                vat_code_id=p["vat_code_id"],
                order_product_id=p["product_id"],
            ))
        amount = Money(
            currency=self.config.property_profile.base_currency,
            gross_value=round(sum_gross, 2),
            tax_values=[TaxValue(code=c, amount=round(v, 2)) for c, v in tax_map.items()],
        )
        order = Order(
            order_id=oid,
            number=number,
            reservation_id=reservation_id,
            customer_id=billing_customer,
            company_id=billing_company,
            state="Enabled",
            order_type=order_type,
            order_items=item_records,
            amount=amount,
            created_utc=now,
            updated_utc=now,
        )
        self.config.orders[oid] = order
        return {"Order": self._order_inline(order)}

    @tool
    def update_order(self, order_id: str, order_items: Optional[list] = None,
                     notes: Optional[str] = None) -> dict:
        """Amend an enabled order's items or amount before it is invoiced.

        Args:
            order_id: UUID of the order.
            order_items: Replacement array of {name, unit_count, unit_amount, product_id?, vat_code_id}.
            notes: Replacement notes.

        Returns:
            Updated Order envelope.
        """
        order = self.config.orders.get(order_id)
        if order is None:
            return self._err("OrderNotFound", "Order not found.")
        if order.state != "Enabled":
            return self._err("OrderNotEditable", "Order is not enabled.",
                             [order.state])
        if self._order_issued_allocated(order_id) is not None:
            return self._err("OrderNotEditable",
                             "Order is allocated to an issued invoice and cannot be amended.")
        if order_items is not None:
            if not order_items:
                return self._err("OrderPostFailed", "At least one order item is required.")
            # validate like post
            parsed = []
            for it in order_items:
                if not isinstance(it, dict):
                    return self._err("OrderPostFailed", "Order items must be objects with name and unit_amount.")
                name = it.get("name")
                unit_count = it.get("unit_count", 1)
                unit_amount = it.get("unit_amount")
                product_id = it.get("product_id")
                vat_code_id = it.get("vat_code_id")
                if not name:
                    return self._err("OrderPostFailed", "Order item name is required.")
                try:
                    unit_count = int(unit_count)
                except (TypeError, ValueError):
                    return self._err("OrderPostFailed", "unit_count must be a positive integer.")
                if unit_count < 1:
                    return self._err("OrderPostFailed", "unit_count must be at least 1.")
                if isinstance(unit_amount, dict):
                    gross = float(unit_amount.get("grossValue", unit_amount.get("gross_value", 0)))
                else:
                    try:
                        gross = float(unit_amount)
                    except (TypeError, ValueError):
                        return self._err("OrderPostFailed", "unit_amount must be a number or money dict.")
                if gross < 0:
                    return self._err("OrderPostFailed", "unit_amount must be non-negative.")
                vat_id = vat_code_id
                if product_id is not None:
                    prod = self.config.products.get(product_id)
                    if prod is None or not prod.enabled:
                        return self._err("OrderPostFailed", f"Product {product_id} not found or disabled.")
                    if vat_id is None:
                        vat_id = prod.vat_code_id
                if vat_id is not None:
                    vat_ids = [e.entry_id for e in self.config.reference_tables.get("vat_codes", [])]
                    vat_codes = [e.code for e in self.config.reference_tables.get("vat_codes", [])]
                    if vat_id not in vat_ids and vat_id not in vat_codes:
                        return self._err("OrderPostFailed", f"Unknown VAT code: {vat_id}.")
                    if vat_id in vat_codes:
                        vat_id = self._vat_id_for_code(vat_id)
                parsed.append({"name": name, "unit_count": unit_count, "gross": gross,
                               "product_id": product_id, "vat_code_id": vat_id})
            sum_gross = 0.0
            tax_map: Dict[str, float] = {}
            item_records = []
            for p in parsed:
                item_gross = round(p["gross"] * p["unit_count"], 2)
                sum_gross += item_gross
                vat_rate = self._vat_rate(p["vat_code_id"]) if p["vat_code_id"] else None
                if vat_rate is not None and vat_rate > 0:
                    tax = item_gross * vat_rate / (1.0 + vat_rate)
                    code = self._vat_code_from_id(p["vat_code_id"]) if p["vat_code_id"] else "VAT-0-EXEMPT"
                    tax_map[code] = tax_map.get(code, 0.0) + tax
                item_records.append(OrderItem(
                    order_item_id=self._next_id({}, "orderitem"),
                    name=p["name"],
                    unit_count=p["unit_count"],
                    unit_amount=Money(currency=self.config.property_profile.base_currency,
                                      gross_value=round(p["gross"], 2)),
                    amount=Money(currency=self.config.property_profile.base_currency,
                                 gross_value=item_gross),
                    vat_code_id=p["vat_code_id"],
                    order_product_id=p["product_id"],
                ))
            order.order_items = item_records
            order.amount = Money(
                currency=self.config.property_profile.base_currency,
                gross_value=round(sum_gross, 2),
                tax_values=[TaxValue(code=c, amount=round(v, 2)) for c, v in tax_map.items()],
            )
        if notes is not None:
            order.notes = notes
        order.updated_utc = self._utc_now()
        return {"Order": self._order_inline(order)}

    @tool
    def get_order(self, order_id: str) -> dict:
        """Read a folio order and its items.

        Args:
            order_id: UUID of the order.

        Returns:
            Order envelope.
        """
        order = self.config.orders.get(order_id)
        if order is None:
            return self._err("OrderNotFound", "Order not found.")
        return {"Order": self._order_inline(order)}

    @tool
    def cancel_order(self, order_id: str, reason: Optional[str] = None) -> dict:
        """Void a posted order that is no longer owed, releasing its folio amount.

        Args:
            order_id: UUID of the order.
            reason: Free-text void reason.

        Returns:
            Disabled Order envelope.
        """
        order = self.config.orders.get(order_id)
        if order is None:
            return self._err("OrderNotFound", "Order not found.")
        if order.state != "Enabled":
            return self._err("OrderAlreadyAllocated", "Order is not enabled.",
                             [order.state])
        if self._order_issued_allocated(order_id) is not None:
            return self._err("OrderAlreadyAllocated",
                             "Order is allocated to an issued invoice; void the invoice instead.")
        order.state = "Disabled"
        order.updated_utc = self._utc_now()
        return {"Order": {
            "Id": order.order_id,
            "Number": order.number,
            "State": order.state,
            "UpdatedUtc": order.updated_utc,
        }}

    @tool
    def create_invoice(self, customer_id: Optional[str] = None, company_id: Optional[str] = None,
                       order_ids: Optional[list] = None,
                       billing_information: Optional[dict] = None,
                       due_date_utc: Optional[str] = None) -> dict:
        """Open an Invoice (state Opened) against a customer or company, allocating order ids.

        Args:
            customer_id: UUID of billed guest; required when no company_id.
            company_id: UUID of billed company; required when no customer_id.
            order_ids: List of Order UUIDs to allocate.
            billing_information: Billing instructions.
            due_date_utc: Explicit due date.

        Returns:
            Created Invoice envelope.
        """
        if company_id is not None and company_id not in self.config.companies:
            return self._err("CompanyNotFound", "Company not found.")
        if customer_id is not None and customer_id not in self.config.customers:
            return self._err("CustomerNotFound", "Customer not found.")
        if company_id is None and customer_id is None:
            return self._err("InvoiceCreateFailed",
                             "A customer_id or company_id billing party is required.")
        oids = order_ids or []
        if not oids:
            return self._err("InvoiceCreateFailed", "At least one order id is required.")
        orders = []
        for oid in oids:
            o = self.config.orders.get(oid)
            if o is None:
                return self._err("OrderNotFound", f"Order {oid} not found.")
            if o.state != "Enabled":
                return self._err("OrderAlreadyAllocated", f"Order {oid} is not enabled.", [o.state])
            if self._order_allocated(oid) is not None:
                return self._err("OrderAlreadyAllocated",
                                 "One or more orders are already allocated to an invoice.",
                                 [oid])
            # billing party match
            if company_id is not None and o.company_id != company_id:
                return self._err("BillingPartyMismatch",
                                 f"Order {oid} is billed to a different party.")
            if company_id is None and customer_id is not None and o.customer_id != customer_id:
                return self._err("BillingPartyMismatch",
                                 f"Order {oid} is billed to a different party.")
            orders.append(o)
        due = due_date_utc
        if due is not None:
            try:
                _parse_datetime_strict(due)
            except ValueError:
                return self._err("InvalidDateRange", "Invalid due date.")
        total = self._sum_money([o.amount for o in orders])
        zero = self._money_obj(0.0)
        now = self._utc_now()
        iid = self._next_id(self.config.invoices, "invoice")
        number = self._next_number("INV", "invoice_seq", _parse_date(now[:10]).year)
        inv = Invoice(
            invoice_id=iid,
            number=number,
            customer_id=customer_id,
            company_id=company_id,
            orders=list(oids),
            state="Opened",
            due_date_utc=due,
            issue_date_utc=None,
            total=total,
            amount_paid=zero,
            remaining=total,
            billing_information=billing_information or {},
            created_utc=now,
            updated_utc=now,
        )
        self.config.invoices[iid] = inv
        return {"Invoice": self._invoice_inline(inv)}

    @tool
    def issue_invoice(self, invoice_id: str) -> dict:
        """Finalize an Opened invoice, posting its lines, freezing allocation, moving to Issued.

        Args:
            invoice_id: UUID of the invoice.

        Returns:
            Issued Invoice envelope.
        """
        inv = self.config.invoices.get(invoice_id)
        if inv is None:
            return self._err("InvoiceNotFound", "Invoice not found.")
        if inv.state != "Opened":
            return self._err("InvoiceNotIssuable", "Invoice is empty or already issued.",
                             [inv.state])
        if not inv.orders:
            return self._err("InvoiceNotIssuable", "Invoice has no allocated orders.")
        now = self._utc_now()
        if inv.due_date_utc is None:
            due_days = self.config.property_profile.policy_windows.get("invoice_due_days", 14)
            inv.due_date_utc = _add_days_utc(now, due_days)
        inv.issue_date_utc = now
        inv.state = "Issued"
        inv.updated_utc = now
        return {"Invoice": self._invoice_inline(inv)}

    @tool
    def void_invoice(self, invoice_id: str, reason: Optional[str] = None) -> dict:
        """Void an issued invoice, releasing its order lines back to the folio.

        Args:
            invoice_id: UUID of the invoice.
            reason: Free-text void reason.

        Returns:
            Voided Invoice envelope.
        """
        inv = self.config.invoices.get(invoice_id)
        if inv is None:
            return self._err("InvoiceNotFound", "Invoice not found.")
        if inv.state == "Voided":
            return self._err("InvoiceHasBalance", "Invoice is already voided.")
        if inv.state != "Issued":
            return self._err("InvoiceHasBalance", "Only issued invoices can be voided.",
                             [inv.state])
        if inv.amount_paid.gross_value > 0:
            return self._err("InvoiceHasBalance",
                             "Invoice has payments applied and cannot be voided.")
        inv.state = "Voided"
        inv.updated_utc = self._utc_now()
        # release order lines back (they remain Enabled, no longer allocated)
        return {"Invoice": {
            "Id": inv.invoice_id,
            "Number": inv.number,
            "State": inv.state,
            "UpdatedUtc": inv.updated_utc,
        }}

    @tool
    def list_invoices(self, state: Optional[str] = None, customer_id: Optional[str] = None,
                      company_id: Optional[str] = None, due_before: Optional[str] = None,
                      limit: int = 20) -> dict:
        """Provide a queue read of invoices by state, customer, company, or due date.

        Args:
            state: Filter by invoice state.
            customer_id: UUID of billed guest to filter by.
            company_id: UUID of billed company to filter by.
            due_before: ISO-8601 date; invoices due on/before this date.
            limit: Maximum results to return.

        Returns:
            Invoices envelope with Cursor.
        """
        if state is not None and state not in INVOICE_STATES:
            return self._err("InvalidValue", f"Invalid invoice state: {state}.")
        matched = []
        for inv in sorted(self.config.invoices.values(), key=lambda x: (x.number,)):
            if state and inv.state != state:
                continue
            if customer_id and inv.customer_id != customer_id:
                continue
            if company_id and inv.company_id != company_id:
                continue
            if due_before and inv.due_date_utc and inv.due_date_utc[:10] > due_before:
                continue
            matched.append(inv)
        result = [{
            "Id": inv.invoice_id,
            "Number": inv.number,
            "State": inv.state,
            "CustomerId": inv.customer_id,
            "CompanyId": inv.company_id,
            "Total": inv.total.inline(),
            "AmountPaid": inv.amount_paid.inline(),
            "Remaining": inv.remaining.inline(),
            "DueDateUtc": inv.due_date_utc,
        } for inv in matched[:max(1, limit)]]
        cursor = None
        if len(matched) > max(1, limit):
            cursor = f"invoices:offset={max(1, limit)}"
        return {"Invoices": result, "Cursor": cursor}

    @tool
    def add_payment(self, customer_id: Optional[str] = None, company_id: Optional[str] = None,
                    payment_type: str = None, amount: Optional[dict] = None,
                    allocations: Optional[list] = None) -> dict:
        """Post a payment and allocate it to one or more issued invoices.

        Args:
            customer_id: UUID of paying guest; required when no company_id.
            company_id: UUID of paying company; required when no customer_id.
            payment_type: Enum: CreditCard, Cash, BankTransfer, GiftVoucher, DebitCard, MobileWallet, CompanyAccount, TravelAgencyVoucher, LoyaltyPoints, Prepayment.
            amount: Money: total received.
            allocations: Array of {invoice_id, amount} allocations.

        Returns:
            Created Payment envelope.
        """
        if payment_type not in PAYMENT_TYPES:
            return self._err("InvalidValue", f"Invalid payment type: {payment_type}.")
        if company_id is None and customer_id is None:
            return self._err("PaymentFailed", "A customer_id or company_id payer is required.")
        if company_id is not None and company_id not in self.config.companies:
            return self._err("CompanyNotFound", "Company not found.")
        if customer_id is not None and customer_id not in self.config.customers:
            return self._err("CustomerNotFound", "Customer not found.")
        if amount is None:
            return self._err("PaymentFailed", "Payment amount is required.")
        gross = 0.0
        if isinstance(amount, dict):
            gross = float(amount.get("grossValue", amount.get("gross_value", 0)))
        else:
            try:
                gross = float(amount)
            except (TypeError, ValueError):
                return self._err("PaymentFailed", "Amount must be a number or money dict.")
        if gross <= 0:
            return self._err("PaymentFailed", "Payment amount must be positive.")
        allocs = allocations or []
        allocated_total = 0.0
        validated = []
        for a in allocs:
            if not isinstance(a, dict):
                return self._err("PaymentFailed", "Allocation must be an object with invoice_id and amount.")
            inv_id = a.get("invoice_id")
            amt = a.get("amount")
            inv = self.config.invoices.get(inv_id)
            if inv is None:
                return self._err("InvoiceNotFound", f"Invoice {inv_id} not found.")
            if inv.state == "Issued" and inv.remaining.gross_value <= 0:
                return self._err("PaymentAllocationExceedsBalance",
                                 f"Invoice {inv_id} is already fully paid.")
            if isinstance(amt, dict):
                amt_f = float(amt.get("grossValue", amt.get("gross_value", 0)))
            else:
                try:
                    amt_f = float(amt)
                except (TypeError, ValueError):
                    return self._err("PaymentFailed", "Allocation amount invalid.")
            if amt_f < 0:
                return self._err("PaymentFailed", "Allocation amount must be non-negative.")
            if inv.state != "Issued":
                return self._err("PaymentAllocationExceedsBalance",
                                 f"Invoice {inv_id} is not issued.",
                                 [inv.state])
            remaining = inv.remaining.gross_value
            if amt_f > remaining + 0.001:
                return self._err("PaymentAllocationExceedsBalance",
                                 f"Allocation exceeds the invoice's remaining balance.",
                                 [f"Remaining {remaining:.2f} < allocation {amt_f:.2f}."])
            validated.append((inv, amt_f))
            allocated_total += amt_f
        # apply
        if gross < allocated_total - 0.001:
            return self._err("PaymentFailed",
                             "Payment amount is less than the allocated total.")
        now = self._utc_now()
        pid = self._next_id(self.config.payments, "payment")
        number = self._next_number("PAY", "payment_seq", _parse_date(now[:10]).year)
        alloc_records = []
        for inv, amt_f in validated:
            new_paid = round(inv.amount_paid.gross_value + amt_f, 2)
            inv.amount_paid = self._money_obj(new_paid)
            inv.remaining = self._money_obj(round(inv.total.gross_value - new_paid, 2))
            if inv.remaining.gross_value <= 0.001:
                inv.state = "Paid"
                inv.remaining = self._money_obj(0.0)
            inv.updated_utc = now
            alloc_records.append({"invoice_id": inv.invoice_id,
                                  "amount": self._money_obj(amt_f)})
        credit = round(gross - allocated_total, 2)
        party = company_id if company_id is not None else customer_id
        if credit > 0:
            self.config.credits[party] = self.config.credits.get(party, 0.0) + credit
            # track credit note inside payment allocations for visibility
        pmt = Payment(
            payment_id=pid,
            number=number,
            customer_id=customer_id,
            company_id=company_id,
            payment_type=payment_type,
            amount=self._money_obj(gross),
            allocated_to=alloc_records,
            received_utc=now,
            created_utc=now,
            updated_utc=now,
        )
        self.config.payments[pid] = pmt
        body = {
            "Id": pmt.payment_id,
            "Number": pmt.number,
            "CustomerId": pmt.customer_id,
            "CompanyId": pmt.company_id,
            "Type": pmt.payment_type,
            "Amount": pmt.amount.inline(),
            "AllocatedTo": [
                {"InvoiceId": ar["invoice_id"], "Amount": ar["amount"].inline()}
                for ar in alloc_records
            ],
            "ReceivedUtc": pmt.received_utc,
            "CreatedUtc": pmt.created_utc,
            "Credit": credit,
        }
        return {"Payment": body}

    @tool
    def list_payments(self, customer_id: Optional[str] = None, company_id: Optional[str] = None,
                      from_date: Optional[str] = None, to_date: Optional[str] = None,
                      type: Optional[str] = None) -> dict:
        """Discover payments by customer, company, date, or type.

        Args:
            customer_id: UUID of paying guest to filter by.
            company_id: UUID of paying company to filter by.
            from_date: ISO-8601 date; inclusive lower bound on received_utc.
            to_date: ISO-8601 date; inclusive upper bound on received_utc.
            type: Filter by payment type.

        Returns:
            Payments envelope.
        """
        matched = []
        for pmt in sorted(self.config.payments.values(), key=lambda x: (x.number,)):
            if customer_id and pmt.customer_id != customer_id:
                continue
            if company_id and pmt.company_id != company_id:
                continue
            if type and pmt.payment_type != type:
                continue
            if from_date and pmt.received_utc[:10] < from_date:
                continue
            if to_date and pmt.received_utc[:10] > to_date:
                continue
            matched.append(pmt)
        result = [{
            "Id": pmt.payment_id,
            "Number": pmt.number,
            "CustomerId": pmt.customer_id,
            "CompanyId": pmt.company_id,
            "Type": pmt.payment_type,
            "Amount": pmt.amount.inline(),
            "AllocatedTo": [
                {"InvoiceId": ar["invoice_id"], "Amount": ar["amount"].inline()}
                for ar in pmt.allocated_to
            ],
            "ReceivedUtc": pmt.received_utc,
        } for pmt in matched]
        return {"Payments": result}

    def _build_deadlines(self, today: date) -> List[dict]:
        """Compute all derived dated obligations."""
        deadlines = []
        midnight_base = timezone.utc

        def add(kind, subject_type, subject_id, obligation, basis_utc, due_utc, consequence):
            due_date = _parse_date(due_utc[:10])
            delta = (due_date - today).days
            if delta < 0:
                status = "Overdue"
            elif delta == 0:
                status = "DueToday"
            else:
                status = "Pending"
            deadlines.append({
                "deadline_id": self._new_uuid(f"deadline-{kind}", len(deadlines)),
                "kind": kind,
                "subject_type": subject_type,
                "subject_id": subject_id,
                "obligation": obligation,
                "basis_utc": basis_utc,
                "due_utc": due_utc,
                "days_remaining": delta,
                "status": status,
                "consequence": consequence,
            })

        now = self._utc_now()
        # Arrivals & departures for open reservations (Enabled/Disabled)
        for res in self.config.reservations.values():
            if res.state in ("CheckedOut", "Canceled", "NoShow"):
                continue
            arr = _parse_date(res.arrival_utc[:10])
            dep = _parse_date(res.departure_utc[:10])
            # Arrival obligation
            add("Arrival", "Reservation", res.reservation_id,
                f"Guest arrival for {res.number}",
                res.arrival_utc, res.arrival_utc,
                "Room held until check-in or no-show window closes.")
            # Departure obligation (checked-in)
            if res.state == "CheckedIn":
                add("Departure", "Reservation", res.reservation_id,
                    f"Scheduled departure for {res.number}",
                    res.departure_utc, res.departure_utc,
                    "Reservation checked out; room set to vacant.")
            # No-show window
            if res.state == "Enabled":
                no_show_open = _as_utc(_with_default_time(
                    arr + timedelta(days=self.config.property_profile.no_show_days), "00:00"))
                add("NoShowWindow", "Reservation", res.reservation_id,
                    f"No-show window for {res.number}",
                    res.arrival_utc, no_show_open,
                    "Un-checked-in reservation marked NoShow; room released.")
        # Rate group expiries
        for rg in self.config.rate_groups.values():
            if rg.expiry_utc:
                add("RateGroupExpiry", "RateGroup", rg.rate_group_id,
                    f"Rate group {rg.name} expires",
                    rg.expiry_utc, rg.expiry_utc,
                    "New bookings at this rate are blocked after expiry.")
        # Group block cutoffs
        for comp in self.config.companies.values():
            if comp.group_block_cutoff_utc:
                add("GroupBlockCutoff", "Company", comp.company_id,
                    f"Group block for {comp.name} cutoff",
                    comp.group_block_cutoff_utc, comp.group_block_cutoff_utc,
                    "Unallocated block inventory released back to retail.")
        # Invoice due dates
        for inv in self.config.invoices.values():
            if inv.state in ("Voided", "Paid"):
                continue
            if inv.state == "Opened" and inv.due_date_utc is None:
                continue
            due = inv.due_date_utc or inv.created_utc
            add("InvoiceDue", "Invoice", inv.invoice_id,
                f"Invoice {inv.number} due",
                inv.issue_date_utc or inv.created_utc, due,
                "Late payment; balance remains outstanding.")
        return deadlines

    @tool
    def list_deadlines(self, kind: Optional[str] = None, subject_id: Optional[str] = None,
                       horizon_days: int = 7, include_overdue: bool = True) -> dict:
        """Recompute the derived dated obligation inventory against the current date.

        Args:
            kind: Filter by deadline kind.
            subject_id: Filter by subject UUID.
            horizon_days: How many days forward to include.
            include_overdue: Whether to include overdue obligations.

        Returns:
            Deadlines envelope.
        """
        if kind is not None and kind not in DEADLINE_KINDS:
            return self._err("InvalidValue", f"Invalid deadline kind: {kind}.")
        today = _today(self.config)
        deadlines = self._build_deadlines(today)
        horizon_date = today + timedelta(days=max(0, horizon_days))
        result = []
        for d in deadlines:
            if kind and d["kind"] != kind:
                continue
            if subject_id and d["subject_id"] != subject_id:
                continue
            if d["status"] == "Overdue" and not include_overdue:
                continue
            if d["status"] == "Pending" and d["days_remaining"] > horizon_days:
                continue
            result.append({
                "Id": d["deadline_id"],
                "Kind": d["kind"],
                "SubjectType": d["subject_type"],
                "SubjectId": d["subject_id"],
                "Obligation": d["obligation"],
                "BasisUtc": d["basis_utc"],
                "DueUtc": d["due_utc"],
                "DaysRemaining": d["days_remaining"],
                "Status": d["status"],
                "Consequence": d["consequence"],
            })
        return {"Deadlines": result}

    def _compute_invoice_remaining(self, inv: Invoice) -> float:
        paid = inv.amount_paid.gross_value
        return max(inv.total.gross_value - paid, 0.0)

    @tool
    def check_compliance(self, as_of_date: Optional[str] = None, horizon_days: int = 7) -> dict:
        """Audit the property for systemic violations and reconcile balances.

        Args:
            as_of_date: ISO-8601 date to evaluate against; defaults to property today.
            horizon_days: How many days forward to include.

        Returns:
            Violations and Reconciliation envelope.
        """
        if as_of_date:
            try:
                audit_date = _parse_date(as_of_date)
            except ValueError:
                return self._err("InvalidDateRange", "Invalid as_of_date.")
        else:
            audit_date = _today(self.config)
        violations = []

        # Overbooked categories
        for cid in self.config.resource_categories:
            total_rooms = len([r for r in self.config.resources.values()
                               if r.resource_category_id == cid and r.status not in ("OutOfOrder", "OutOfService")])
            active = [r for r in self.config.reservations.values()
                      if r.resource_category_id == cid and r.state in ("Enabled", "CheckedIn")]
            if len(active) > total_rooms:
                violations.append({
                    "Category": "OverbookedCategory",
                    "Severity": "High",
                    "SubjectId": cid,
                    "Description": f"Category is overbooked: {len(active)} active stays for {total_rooms} rooms.",
                })

        today = audit_date
        # CheckedIn without folio
        for res in self.config.reservations.values():
            if res.state == "CheckedIn":
                orders = [o for o in self.config.orders.values()
                          if o.reservation_id == res.reservation_id and o.state == "Enabled"]
                if not orders:
                    violations.append({
                        "Category": "InHouseWithoutFolio",
                        "Severity": "Medium",
                        "SubjectId": res.reservation_id,
                        "Description": f"Checked-in stay {res.number} has no folio orders.",
                    })
            # no-show overdue
            if res.state == "Enabled":
                arr = _parse_date(res.arrival_utc[:10])
                window = arr + timedelta(days=self.config.property_profile.no_show_days)
                if today >= window:
                    violations.append({
                        "Category": "OverdueNoShowWindow",
                        "Severity": "Medium",
                        "SubjectId": res.reservation_id,
                        "Description": f"Reservation {res.number} past no-show window ({window.isoformat()}).",
                    })
        # CheckedOut with outstanding/invoice gaps
        for res in self.config.reservations.values():
            if res.state == "CheckedOut":
                outstanding = self._folio_outstanding(res.reservation_id)
                if outstanding > 0:
                    violations.append({
                        "Category": "CheckedOutOutstanding",
                        "Severity": "High",
                        "SubjectId": res.reservation_id,
                        "Description": f"Checked-out stay {res.number} has outstanding {outstanding:.2f}.",
                    })
        # Occupied rooms without CheckedIn reservation
        for room in self.config.resources.values():
            if room.status in ("OccupiedClean", "OccupiedDirty"):
                has_res = any(r.assigned_resource_id == room.resource_id and r.state == "CheckedIn"
                              for r in self.config.reservations.values())
                if not has_res:
                    violations.append({
                        "Category": "OccupiedWithoutReservation",
                        "Severity": "High",
                        "SubjectId": room.resource_id,
                        "Description": f"Room {room.name} is {room.status} without a checked-in reservation.",
                    })
        # Overdue invoices with remaining > 0
        for inv in self.config.invoices.values():
            if inv.state in ("Issued", "Opened") and inv.due_date_utc:
                due = _parse_date(inv.due_date_utc[:10])
                remaining = self._compute_invoice_remaining(inv)
                if due < today and remaining > 0.001:
                    violations.append({
                        "Category": "OverdueInvoice",
                        "Severity": "Medium",
                        "SubjectId": inv.invoice_id,
                        "Description": f"Invoice {inv.number} overdue by {(today - due).days} days, {remaining:.2f} remaining.",
                    })
        # Reconciliation
        total_outstanding = sum(
            self._compute_invoice_remaining(inv)
            for inv in self.config.invoices.values()
            if inv.state in ("Issued", "Opened", "Paid")
        )
        total_credit = sum(self.config.credits.values())
        # gross folio vs paid
        folio_gross = sum(o.amount.gross_value for o in self.config.orders.values() if o.state == "Enabled")
        pmt_total = sum(p.amount.gross_value for p in self.config.payments.values())
        balance_ok = abs(total_outstanding - 0.0) < 0.01
        return {
            "Violations": violations,
            "Reconciliation": {
                "TotalOutstanding": self._money_obj(total_outstanding).inline(),
                "TotalCredit": self._money_obj(total_credit).inline(),
                "BalanceOk": balance_ok,
            },
        }


TOOL_CLASS = HotelFrontOfficeDesk