"""PropertyManagementDesk — full rental lifecycle operations desk."""

from __future__ import annotations

import re
from datetime import date, timedelta
from typing import Dict, List, Optional

from pydantic import BaseModel, Field

from src.utils.decorator import tool

# ---------------------------------------------------------------------------
# Reference tables
# ---------------------------------------------------------------------------
PROPERTY_TYPES = ["Apartment Building", "Multi-Family Complex", "House", "Duplex",
                  "Condominium", "Townhouse", "Commercial", "Mixed-Use"]
UNIT_STATUS = ["Rented", "Vacant", "Off Market", "Ready"]
LEASE_STATUS = ["Draft", "Current", "Past"]
RENT_FREQUENCIES = ["Monthly", "Semi-Monthly", "Weekly", "Quarterly"]
CHARGE_TYPES = ["Rent", "Late Fee", "Pet Fee", "Utilities", "Repair", "Other",
                "Move-out", "Deposit Deduction"]
PAYMENT_METHODS = ["Credit Card", "ACH", "Cash", "Check", "Money Order"]
WORK_ORDER_STATUS = ["Open", "In Progress", "Completed", "Cancelled"]
WORK_ORDER_PRIORITY = ["Low", "Normal", "High", "Emergency"]
TRADES = ["Plumbing", "Electrical", "HVAC", "Carpentry", "Locksmith", "Pest Control",
          "Painting", "Appliance Repair", "Landscaping", "Cleaning"]
NOTICE_TYPES = ["Pay-or-Quit", "Cure-or-Quit", "Rent-Increase", "Non-Renewal", "Deposit-Disposition"]
TENANT_STATUS = ["Prospect", "Pending", "Active", "Former"]
VENDOR_STATUS = ["Active", "Inactive"]
PROPERTY_STATUS = ["Active", "On-Course-Hold"]
DEADLINE_CATEGORIES = ["deposit_return", "late_fee", "pay_or_quit", "rent_increase",
                       "nonrenewal", "work_order", "charge_due"]
ERROR_CODES = ["UnitNotFound", "LeaseNotFound", "ChargeNotFound", "WorkOrderNotFound",
               "TenantConflict", "UnitOccupied", "InvalidDateRange", "LateFeeNotYetDue",
               "LateFeeCapExceeded", "DepositAlreadyReturned", "VendorRequired",
               "InvalidTransition", "PaymentExceedsDue", "NoticeTypeInvalid",
               "UnknownReferenceTable", "AddressValidation", "InvalidEmail",
               "DuplicateUnitNumber", "InvalidStatus", "DepositExceedsLimits",
               "LeaseNotCurrent", "MoveOutDateInFuture", "DeductionsExceedDeposit",
               "UnitVacant", "TenantMismatch", "VendorInactive", "DuplicateVendor",
               "LeaseInactive", "NoOutstandingCharges", "AllocationMismatch",
               "ChargeTypeInvalid"]

# Reference tables for get_reference_data
REFERENCE_TABLES = {
    "property_types": PROPERTY_TYPES,
    "unit_status": UNIT_STATUS,
    "lease_status": LEASE_STATUS,
    "rent_frequencies": RENT_FREQUENCIES,
    "charge_types": CHARGE_TYPES,
    "payment_methods": PAYMENT_METHODS,
    "work_order_status": WORK_ORDER_STATUS,
    "work_order_priority": WORK_ORDER_PRIORITY,
    "trades": TRADES,
    "notice_types": NOTICE_TYPES,
    "tenant_status": TENANT_STATUS,
    "vendor_status": VENDOR_STATUS,
    "property_status": PROPERTY_STATUS,
    "deadline_categories": DEADLINE_CATEGORIES,
    "error_codes": ERROR_CODES,
}

_CODE_MAP = {
    "Monthly": "MONTHLY", "Semi-Monthly": "SEMI_MONTHLY", "Weekly": "WEEKLY", "Quarterly": "QUARTERLY",
    "Apartment Building": "APARTMENT_BUILDING", "Multi-Family Complex": "MULTI_FAMILY_COMPLEX",
    "House": "HOUSE", "Duplex": "DUPLEX", "Condominium": "CONDOMINIUM", "Townhouse": "TOWNHOUSE",
    "Commercial": "COMMERCIAL", "Mixed-Use": "MIXED_USE",
    "Rented": "RENTED", "Vacant": "VACANT", "Off Market": "OFF_MARKET", "Ready": "READY",
    "Draft": "DRAFT", "Current": "CURRENT", "Past": "PAST",
    "Rent": "RENT", "Late Fee": "LATE_FEE", "Pet Fee": "PET_FEE", "Utilities": "UTILITIES",
    "Repair": "REPAIR", "Other": "OTHER", "Move-out": "MOVE_OUT", "Deposit Deduction": "DEPOSIT_DEDUCTION",
    "Credit Card": "CREDIT_CARD", "ACH": "ACH", "Cash": "CASH", "Check": "CHECK", "Money Order": "MONEY_ORDER",
    "Open": "OPEN", "In Progress": "IN_PROGRESS", "Completed": "COMPLETED", "Cancelled": "CANCELLED",
    "Low": "LOW", "Normal": "NORMAL", "High": "HIGH", "Emergency": "EMERGENCY",
    "Plumbing": "PLUMBING", "Electrical": "ELECTRICAL", "HVAC": "HVAC", "Carpentry": "CARPENTRY",
    "Locksmith": "LOCKSMITH", "Pest Control": "PEST_CONTROL", "Painting": "PAINTING",
    "Appliance Repair": "APPLIANCE_REPAIR", "Landscaping": "LANDSCAPING", "Cleaning": "CLEANING",
    "Pay-or-Quit": "PAY_OR_QUIT", "Cure-or-Quit": "CURE_OR_QUIT", "Rent-Increase": "RENT_INCREASE",
    "Non-Renewal": "NON_RENEWAL", "Deposit-Disposition": "DEPOSIT_DISPOSITION",
    "Prospect": "PROSPECT", "Pending": "PENDING", "Active": "ACTIVE", "Former": "FORMER",
    "Inactive": "INACTIVE", "On-Course-Hold": "ON_COURSE_HOLD", "On Market": "ON_MARKET",
    "Not On Market": "NOT_ON_MARKET",
}

# ---------------------------------------------------------------------------
# Entities
# ---------------------------------------------------------------------------

class PolicyWindows(BaseModel):
    """Statutory and business windows used to derive deadlines."""
    deposit_return_days: int = Field(default=30, ge=0, description="Days to return security deposit")
    late_fee_grace_days: int = Field(default=5, ge=0, description="Grace days before late fee is postable")
    rent_due_day: int = Field(default=1, ge=1, le=28, description="Day of month rent is due")
    good_faith_estimate_days: int = Field(default=14, ge=0, description="Days for good-faith estimate")
    pay_or_quit_days: int = Field(default=3, ge=0, description="Pay-or-quit notice window days")
    rent_increase_days: int = Field(default=30, ge=0, description="Rent-increase notice window days")
    nonrenewal_days: int = Field(default=30, ge=0, description="Non-renewal notice window days")
    work_order_response_days: int = Field(default=3, ge=0, description="Work order response window days")
    late_fee_cap_percent: float = Field(default=5.0, ge=0, description="Late fee cap as percent of rent")
    max_deposit_months: int = Field(default=2, ge=1, description="Max deposit in rent multiples")


class DeskProfile(BaseModel):
    """Identity and single simulated clock of the desk."""
    company_name: str = Field(default="Harbor Property Management", description="Company name")
    company_id: str = Field(default="PM-1", description="Company identifier")
    base_currency: str = Field(default="USD", description="Currency code")
    policy_windows: PolicyWindows = Field(default_factory=PolicyWindows, description="Policy windows")
    jurisdiction: str = Field(default="CA", description="State code")


class Address(BaseModel):
    """Physical address object."""
    AddressLine1: str = Field(default="", description="Street address line 1")
    City: str = Field(default="", description="City")
    State: str = Field(default="", description="State code")
    PostalCode: str = Field(default="", description="Postal code")
    Country: str = Field(default="US", description="Country")


class Property(BaseModel):
    """A managed building that groups units."""
    id: int = Field(..., ge=0, description="Primary key of the property")
    name: str = Field(..., description="Name of the building")
    address: Address = Field(default_factory=Address, description="Physical address")
    property_type: str = Field(..., description="Reference value from property_types")
    status: str = Field(default="Active", description="Active or On-Course-Hold")
    unit_count: int = Field(default=0, ge=0, description="Derived count of units")
    created_at: str = Field(..., description="ISO date of creation")


class Unit(BaseModel):
    """A rentable, addressable space inside a Property."""
    id: str = Field(..., description="Unit-N identifier")
    property_id: int = Field(..., ge=0, description="Owning property primary key")
    unit_number: str = Field(..., description="Unit label within property")
    status: str = Field(default="Vacant", description="Rented, Vacant, Off Market, or Ready")
    rent_status: str = Field(default="On Market", description="On Market or Not On Market")
    beds: int = Field(default=0, ge=0, description="Bedroom count")
    baths: int = Field(default=0, ge=0, description="Bathroom count")
    square_footage: int = Field(default=0, ge=0, description="Area in square feet")
    market_rent: float = Field(default=0.0, ge=0, description="USD market rent per month")
    current_lease_id: Optional[str] = Field(default=None, description="Active lease id or null")
    physical_address: Address = Field(default_factory=Address, description="Address object")


class Tenant(BaseModel):
    """A person renting or being onboarded to rent."""
    id: str = Field(..., description="Tenant-N identifier")
    firstname: str = Field(..., description="First name")
    lastname: str = Field(..., description="Last name")
    email: str = Field(..., description="Email address")
    mobile_phone: str = Field(default="", description="Phone in E.164 format")
    status: str = Field(default="Prospect", description="Prospect, Pending, Active, or Former")
    move_in_date: Optional[str] = Field(default=None, description="ISO move-in date or null")
    created_at: str = Field(default="", description="ISO date of creation")


class RentCharge(BaseModel):
    """A single scheduled rent period of a lease."""
    id: str = Field(..., description="RentCharge-N identifier")
    lease_id: str = Field(..., description="Owning lease id")
    period_start: str = Field(..., description="ISO start of rent period")
    period_end: str = Field(..., description="ISO end of rent period")
    due_date: str = Field(..., description="Derived due date")
    amount: float = Field(..., ge=0, description="USD rent for the period")
    status: str = Field(default="Due", description="Due, Partial, Paid, or Void")
    paid_amount: float = Field(default=0.0, ge=0, description="USD applied so far")
    grace_through: str = Field(..., description="due_date + late_fee_grace_days")


class Charge(BaseModel):
    """A one-time financial obligation posted to a lease."""
    id: str = Field(..., description="Charge-N identifier")
    lease_id: str = Field(..., description="Owning lease id")
    charge_type: str = Field(..., description="One of the charge_types reference values")
    amount: float = Field(..., ge=0, description="USD amount")
    posted_date: str = Field(..., description="ISO date posted")
    due_date: str = Field(..., description="ISO due date")
    status: str = Field(default="Unpaid", description="Unpaid, Partial, Paid, or Void")
    applied_balance: float = Field(default=0.0, ge=0, description="USD still owed")


class Payment(BaseModel):
    """Money received from a tenant applied to charges."""
    id: str = Field(..., description="Payment-N identifier")
    lease_id: str = Field(..., description="Owning lease id")
    amount: float = Field(..., ge=0, description="USD received")
    method: str = Field(..., description="Payment method reference value")
    received_date: str = Field(..., description="ISO date received")
    allocation: List[dict] = Field(default_factory=list, description="[{charge_id, amount}]")
    overpayment: float = Field(default=0.0, ge=0, description="USD excess stored on lease")
    status: str = Field(default="Posted", description="Posted or Refunded")
    created_at: str = Field(default="", description="ISO date of posting")


class WorkOrder(BaseModel):
    """A maintenance request on a unit assigned to a vendor."""
    id: str = Field(..., description="WorkOrder-N identifier")
    unit_id: str = Field(..., description="Unit-N identifier")
    tenant_id: Optional[str] = Field(default=None, description="Tenant identifier")
    description: str = Field(..., description="Description of task")
    priority: str = Field(default="Normal", description="Low, Normal, High, or Emergency")
    status: str = Field(default="Open", description="Open, In Progress, Completed, or Cancelled")
    trade: str = Field(..., description="Trade reference value")
    vendor_id: Optional[str] = Field(default=None, description="Vendor-N once assigned")
    estimated_cost: float = Field(default=0.0, ge=0, description="USD estimated cost")
    due_date: str = Field(..., description="Derived response due date")
    completed_by: Optional[str] = Field(default=None, description="Vendor-N at completion")
    actual_cost: Optional[float] = Field(default=None, ge=0, description="USD actual cost")
    created_at: str = Field(..., description="ISO creation date")
    closed_at: Optional[str] = Field(default=None, description="ISO completion/cancel date")


class Vendor(BaseModel):
    """A contractor or service provider."""
    id: str = Field(..., description="Vendor-N identifier")
    company_name: str = Field(..., description="Company name")
    trade: str = Field(..., description="Trade reference value")
    email: str = Field(default="", description="Email address")
    phone: str = Field(default="", description="Phone number")
    status: str = Field(default="Active", description="Active or Inactive")
    created_at: str = Field(..., description="ISO creation date")


class Notice(BaseModel):
    """A formal landlord-tenant communication that opens a statutory deadline."""
    id: str = Field(..., description="Notice-N identifier")
    notice_type: str = Field(..., description="One of notice_types reference values")
    lease_id: str = Field(..., description="Owning lease id")
    issued_date: str = Field(..., description="ISO date issued")
    dated_for: str = Field(..., description="ISO date the notice is dated for")
    response_due: str = Field(..., description="Derived ISO date by which to respond")
    status: str = Field(default="Issued", description="Issued, Served, or Withdrawn")
    body: str = Field(default="", description="Free-text body")
    created_at: str = Field(..., description="ISO creation date")


class DepositDisposition(BaseModel):
    """Result of return_security_deposit."""
    refund_amount: float = Field(...)
    deductions: List[dict] = Field(default_factory=list)
    refund_method: str = Field(default="")
    returned_on: str = Field(default="")
    days_used: int = Field(default=0)


class Lease(BaseModel):
    """The agreement binding tenants to a unit."""
    id: str = Field(..., description="Lease-N identifier")
    unit_id: str = Field(..., description="Unit-N identifier")
    tenant_ids: List[str] = Field(default_factory=list, description="Tenant identifiers")
    start_date: str = Field(..., description="ISO start date")
    end_date: str = Field(..., description="ISO end date")
    move_in_date: str = Field(..., description="ISO move-in date")
    rent: float = Field(..., ge=0, description="Base monthly rent USD")
    rent_frequency: str = Field(default="Monthly", description="Rent frequency")
    security_deposit: float = Field(default=0.0, ge=0, description="USD security deposit")
    status: str = Field(default="Current", description="Draft, Current, or Past")
    renewal_of_lease_id: Optional[str] = Field(default=None, description="Prior lease id or null")
    move_out_date: Optional[str] = Field(default=None, description="ISO move-out date or null")
    deposit_disposition: Optional[DepositDisposition] = Field(default=None, description="Deposit result")
    overpayment: float = Field(default=0.0, ge=0, description="Accrued USD overpayment")
    created_at: str = Field(..., description="ISO creation date")


class DeadlineRow(BaseModel):
    """A derived, never-stored dated-obligation inventory row."""
    deadline_id: str = Field(..., description="dl-N identifier")
    category: str = Field(..., description="Deadline category")
    subject_type: str = Field(..., description="Entity type of subject")
    subject_id: str = Field(..., description="Subject identifier")
    obligation: str = Field(..., description="Human-readable obligation")
    basis_at: str = Field(..., description="ISO date the clock started")
    due_at: str = Field(..., description="Derived ISO due date")
    days_remaining: int = Field(..., description="Whole days from today to due_at")
    status: str = Field(..., description="Due, Met, At-Risk, or Missed")
    consequence: str = Field(..., description="Consequence of missing")


class MainModel(BaseModel):
    """Top-level scenario model holding the full desk state."""
    current_time: str = Field(default="2025-02-20T00:00:00Z", description="Current time ISO-8601")
    profile: DeskProfile = Field(default_factory=DeskProfile, description="Desk identity and clock")
    properties: Dict[int, Property] = Field(default={}, description="Properties keyed by id")
    units: Dict[str, Unit] = Field(default={}, description="Units keyed by Unit-N")
    tenants: Dict[str, Tenant] = Field(default={}, description="Tenants keyed by Tenant-N")
    leases: Dict[str, Lease] = Field(default={}, description="Leases keyed by Lease-N")
    rent_charges: Dict[str, RentCharge] = Field(default={}, description="Rent charges keyed by id")
    charges: Dict[str, Charge] = Field(default={}, description="Charges keyed by Charge-N")
    payments: Dict[str, Payment] = Field(default={}, description="Payments keyed by Payment-N")
    work_orders: Dict[str, WorkOrder] = Field(default={}, description="Work orders keyed by WorkOrder-N")
    vendors: Dict[str, Vendor] = Field(default={}, description="Vendors keyed by Vendor-N")
    notices: Dict[str, Notice] = Field(default={}, description="Notices keyed by Notice-N")

    # ID counters
    property_seq: int = Field(default=0, description="Next property id")
    unit_seq: int = Field(default=0, description="Next unit number")
    tenant_seq: int = Field(default=0, description="Next tenant number")
    lease_seq: int = Field(default=0, description="Next lease number")
    rent_charge_seq: int = Field(default=0, description="Next rent charge number")
    charge_seq: int = Field(default=0, description="Next charge number")
    payment_seq: int = Field(default=0, description="Next payment number")
    work_order_seq: int = Field(default=0, description="Next work order number")
    vendor_seq: int = Field(default=0, description="Next vendor number")
    notice_seq: int = Field(default=0, description="Next notice number")


DATABASE_SCHEMA = [PolicyWindows, Address, Property, Unit, Tenant, RentCharge, Charge,
                   Payment, WorkOrder, Vendor, Notice, DepositDisposition, Lease,
                   DeadlineRow, DeskProfile, MainModel]


def _validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Domain-invariant validation for author edits."""
    # placeholder used by host; domain invariants checked inline where simple
    return None


AUTHORING_POLICY = {
    "seed": ["/profile", "/properties", "/units", "/tenants", "/leases",
             "/rent_charges", "/charges", "/payments", "/work_orders", "/vendors", "/notices"],
    "advance": ["/profile"],
    "protected": ["/profile/company_id", "/profile/base_currency"],
    "collections": {
        "/units": {"key": "id", "counter": "/unit_seq"},
        "/tenants": {"key": "id", "counter": "/tenant_seq"},
        "/leases": {"key": "id", "counter": "/lease_seq"},
        "/rent_charges": {"key": "id", "counter": "/rent_charge_seq"},
        "/charges": {"key": "id", "counter": "/charge_seq"},
        "/payments": {"key": "id", "counter": "/payment_seq"},
        "/work_orders": {"key": "id", "counter": "/work_order_seq"},
        "/vendors": {"key": "id", "counter": "/vendor_seq"},
        "/notices": {"key": "id", "counter": "/notice_seq"},
    },
}


# ---------------------------------------------------------------------------
# Environment class
# ---------------------------------------------------------------------------

class PropertyManagementDesk:
    """Operations desk of a property-management company."""

    def __init__(self, config: dict):
        """Initialize the environment; ALL state lives in self.config."""
        self.config = MainModel(**config)
        self._deadline_gen = 0  # transient response-scoped deadline id counter, never persisted
        if not self.config.properties:
            self._seed_default_world()

    # ---------------------------------------------------------------- helpers

    def _today(self) -> str:
        return self._now()

    def _now(self) -> str:
        return self.config.current_time[:10]

    def _parse(self, d: str) -> date:
        return date.fromisoformat(d)

    def _fmt(self, d: date) -> str:
        return d.isoformat()

    def _next_business_day(self, d: date) -> date:
        while d.weekday() >= 5:  # Sat=5, Sun=6
            d += timedelta(days=1)
        return d

    def _add_days(self, base: str, days: int) -> str:
        return self._fmt(self._parse(base) + timedelta(days=days))

    def _policy(self, key: str):
        return getattr(self.config.profile.policy_windows, key)

    def _alloc(self, prefix: str, seq_attr: str) -> int:
        """Allocate the next free numeric id for a sequence, skipping used ids."""
        taken = set()
        for model in self.config.model_dump().values():
            if isinstance(model, dict):
                for key in model.keys():
                    if isinstance(key, str) and key.startswith(prefix):
                        try:
                            taken.add(int(key.split("-")[1]))
                        except (IndexError, ValueError):
                            pass
        seq = getattr(self.config, seq_attr)
        while seq in taken:
            seq += 1
        setattr(self.config, seq_attr, seq + 1)
        return seq

    def _get_unit(self, unit_id: str) -> Optional[Unit]:
        return self.config.units.get(unit_id)

    def _get_lease(self, lease_id: str):
        return self.config.leases.get(lease_id)

    def _deadline_id(self) -> str:
        """Return a unique deadline id without writing state (deadlines are never stored)."""
        self._deadline_gen += 1
        return f"dl-{self._deadline_gen}"

    def _deadline_status(self, due_at: str, today: str) -> str:
        days = (self._parse(due_at) - self._parse(today)).days
        if days < 0:
            return "Missed"
        if days <= 2:
            return "At-Risk"
        return "Due"

    def _reference_rows(self, values: List[str], filter_str: Optional[str]):
        rows = []
        for v in values:
            if filter_str and filter_str.lower() not in v.lower():
                continue
            rows.append({"Value": v, "Code": _CODE_MAP.get(v, v.upper().replace(" ", "_").replace("-", "_"))})
        return rows

    def _rent_schedule_terms(self, start_date: str, end_date: str, frequency: str):
        """Generate (period_start, period_end) list covering [start, end]."""
        start = self._parse(start_date)
        end = self._parse(end_date)
        terms = []
        if frequency == "Monthly":
            cur = start
            while True:
                if cur.year == end.year and cur.month == end.month:
                    terms.append((cur, end))
                    break
                # next month start
                if cur.month == 12:
                    nxt = date(cur.year + 1, 1, 1)
                else:
                    nxt = date(cur.year, cur.month + 1, 1)
                if nxt > end:
                    terms.append((cur, end))
                    break
                terms.append((cur, nxt - timedelta(days=1)))
                cur = nxt
        elif frequency == "Weekly":
            cur = start
            while cur <= end:
                nxt = cur + timedelta(days=6)
                if nxt > end:
                    nxt = end
                terms.append((cur, nxt))
                cur = nxt + timedelta(days=1)
        elif frequency == "Quarterly":
            cur = start
            while True:
                # advance 3 months
                m = cur.month + 3
                y = cur.year + (m - 1) // 12
                m = (m - 1) % 12 + 1
                nxt = date(y, m, 1)
                if nxt > end:
                    terms.append((cur, end))
                    break
                terms.append((cur, nxt - timedelta(days=1)))
                cur = nxt
        elif frequency == "Semi-Monthly":
            # two periods per month: 1st-15th, 16th-end
            cur = start
            while True:
                if cur.day <= 15:
                    seg_end = date(cur.year, cur.month, 15)
                else:
                    # end of month
                    if cur.month == 12:
                        seg_end = date(cur.year, 12, 31)
                    else:
                        nxtm = date(cur.year, cur.month + 1, 1)
                        seg_end = nxtm - timedelta(days=1)
                if seg_end > end:
                    seg_end = end
                terms.append((cur, seg_end))
                if seg_end == end:
                    break
                cur = seg_end + timedelta(days=1)
        return terms

    def _rent_due_date(self, period_start: str) -> str:
        """Derive due date from rent_due_day and period start."""
        start = self._parse(period_start)
        due_day = self._policy("rent_due_day")
        year, month = start.year, start.month
        last_day = (date(year + (1 if month == 12 else 0), 1 if month == 12 else month + 1, 1)
                    - timedelta(days=1)).day
        dd = min(due_day, last_day)
        return self._fmt(date(year, month, dd))

    def _natural_period_end(self, ps: date, frequency: str) -> date:
        """Last day of the full rent period that starts at ps."""
        if frequency == "Weekly":
            return ps + timedelta(days=6)
        if frequency == "Quarterly":
            m = ps.month + 3
            return date(ps.year + (m - 1) // 12, (m - 1) % 12 + 1, 1) - timedelta(days=1)
        if frequency == "Semi-Monthly" and ps.day <= 15:
            return date(ps.year, ps.month, 15)
        nxt = date(ps.year + (1 if ps.month == 12 else 0), 1 if ps.month == 12 else ps.month + 1, 1)
        return nxt - timedelta(days=1)

    def _build_rent_charges(self, lease: Lease) -> List[RentCharge]:
        terms = self._rent_schedule_terms(lease.start_date, lease.end_date, lease.rent_frequency)
        rows = []
        for idx, (ps, pe) in enumerate(terms):
            due = self._rent_due_date(self._fmt(ps))
            grace = self._add_days(due, self._policy("late_fee_grace_days"))
            rc_id = f"RentCharge-{self._alloc('RentCharge-', 'rent_charge_seq')}"
            amount = lease.rent
            if idx == len(terms) - 1:
                # A final period cut short by end_date is prorated by days, not billed in full.
                full_days = (self._natural_period_end(ps, lease.rent_frequency) - ps).days + 1
                used_days = (pe - ps).days + 1
                if used_days < full_days:
                    amount = round(lease.rent * used_days / full_days, 2)
            rc = RentCharge(
                id=rc_id, lease_id=lease.id,
                period_start=self._fmt(ps), period_end=self._fmt(pe),
                due_date=due, amount=amount, grace_through=grace,
            )
            self.config.rent_charges[rc_id] = rc
            rows.append(rc)
        return rows

    def _outstanding_charges(self, lease: Lease):
        """All non-void non-paid rent charges and charges for the lease, oldest due first."""
        items = []
        for rc in self.config.rent_charges.values():
            if rc.lease_id == lease.id and rc.status in ("Due", "Partial"):
                items.append(("RentCharge", rc.id, rc.due_date, rc.amount - rc.paid_amount))
        for ch in self.config.charges.values():
            if ch.lease_id == lease.id and ch.status in ("Unpaid", "Partial") and ch.applied_balance > 0:
                items.append(("Charge", ch.id, ch.due_date, ch.applied_balance))
        items.sort(key=lambda x: x[2])
        return items

    def _outstanding_total(self, lease: Lease) -> float:
        return sum(x[3] for x in self._outstanding_charges(lease))

    def _late_fee_deadlines(self, lease: Lease, today: str) -> List[Dict]:
        rows = []
        for rc in self.config.rent_charges.values():
            if rc.lease_id != lease.id or rc.status != "Due":
                continue
            due = rc.due_date
            if due > today:
                continue  # not yet due
            grace = rc.grace_through
            due_dt = self._parse(grace)
            days = (due_dt - self._parse(today)).days
            if days < 0:
                status = "Missed"
                consequence = "Late fee cap exceeded window; uncollected"
            elif days <= 2:
                status = "At-Risk"
                consequence = "Late fee cap 5% of rent"
            else:
                status = "Due"
                consequence = "Late fee cap 5% of rent"
            rows.append({
                "deadline_id": self._deadline_id(),
                "category": "late_fee",
                "subject_type": "RentCharge",
                "subject_id": rc.id,
                "obligation": "Rent due; grace ends and late fee postable",
                "basis_at": due,
                "due_at": grace,
                "days_remaining": days,
                "status": status,
                "consequence": consequence,
            })
        return rows

    def _deposit_return_deadline(self, lease: Lease, today: str):
        if not lease.move_out_date or lease.deposit_disposition:
            return None
        basis = lease.move_out_date
        due = self._add_days(basis, self._policy("deposit_return_days"))
        days = (self._parse(due) - self._parse(today)).days
        if lease.deposit_disposition:
            status = "Met"
        elif days < 0:
            status = "Missed"
        elif days <= 2:
            status = "At-Risk"
        else:
            status = "Due"
        return {
            "deadline_id": self._deadline_id(),
            "category": "deposit_return",
            "subject_type": "Lease",
            "subject_id": lease.id,
            "obligation": "Return security deposit or provide itemized statement",
            "basis_at": basis,
            "due_at": due,
            "days_remaining": days,
            "status": status,
            "consequence": "Full deposit liability if not returned",
        }

    def _notice_deadlines(self, lease: Lease, today: str) -> List[Dict]:
        rows = []
        for n in self.config.notices.values():
            if n.lease_id != lease.id or n.status == "Withdrawn":
                continue
            if n.notice_type not in ("Pay-or-Quit", "Rent-Increase", "Non-Renewal"):
                continue
            due = n.response_due
            days = (self._parse(due) - self._parse(today)).days
            if days < 0:
                status = "Missed"
            elif days <= 2:
                status = "At-Risk"
            else:
                status = "Due"
            cat = {
                "Pay-or-Quit": "pay_or_quit",
                "Rent-Increase": "rent_increase",
                "Non-Renewal": "nonrenewal",
            }[n.notice_type]
            conseq = {
                "pay_or_quit": "Move-out or eviction referral required before expiry",
                "rent_increase": "Rent increase must be dated for after notice window",
                "nonrenewal": "Non-renewal must be given before lease term auto-renews",
            }[cat]
            rows.append({
                "deadline_id": self._deadline_id(),
                "category": cat,
                "subject_type": "Notice",
                "subject_id": n.id,
                "obligation": f"{n.notice_type} notice requires action by due date",
                "basis_at": n.dated_for,
                "due_at": due,
                "days_remaining": days,
                "status": status,
                "consequence": conseq,
            })
        return rows

    def _work_order_deadlines(self, today: str) -> List[Dict]:
        rows = []
        for wo in self.config.work_orders.values():
            if wo.status in ("Completed", "Cancelled"):
                continue
            due = wo.due_date
            days = (self._parse(due) - self._parse(today)).days
            if days < 0:
                status = "Missed"
            elif days <= 2:
                status = "At-Risk"
            else:
                status = "Due"
            rows.append({
                "deadline_id": self._deadline_id(),
                "category": "work_order",
                "subject_type": "WorkOrder",
                "subject_id": wo.id,
                "obligation": f"{wo.priority} priority work order response due",
                "basis_at": wo.created_at,
                "due_at": due,
                "days_remaining": days,
                "status": status,
                "consequence": "Vacancy turnaround delay / tenant hardship",
            })
        return rows

    def _charge_deadlines(self, lease: Lease, today: str) -> List[Dict]:
        rows = []
        for ch in self.config.charges.values():
            if ch.lease_id != lease.id or ch.status in ("Void", "Paid"):
                continue
            due = ch.due_date
            days = (self._parse(due) - self._parse(today)).days
            if days < 0:
                status = "Missed"
            elif days <= 2:
                status = "At-Risk"
            else:
                status = "Due"
            rows.append({
                "deadline_id": self._deadline_id(),
                "category": "charge_due",
                "subject_type": "Charge",
                "subject_id": ch.id,
                "obligation": f"{ch.charge_type} charge due",
                "basis_at": ch.posted_date,
                "due_at": due,
                "days_remaining": days,
                "status": status,
                "consequence": "Uncollected obligation; follow-up collection required",
            })
        return rows

    def _all_deadlines(self, today: Optional[str] = None) -> List[Dict]:
        today = today or self._today()
        rows = []
        for lease in self.config.leases.values():
            rows.extend(self._late_fee_deadlines(lease, today))
            dr = self._deposit_return_deadline(lease, today)
            if dr:
                rows.append(dr)
            rows.extend(self._notice_deadlines(lease, today))
            rows.extend(self._charge_deadlines(lease, today))
        rows.extend(self._work_order_deadlines(today))
        rows.sort(key=lambda r: (r["due_at"], r["deadline_id"]))
        return rows

    def _lease_dict(self, lease: Lease, include_detail: bool = False) -> dict:
        d = {
            "Id": lease.id,
            "UnitId": lease.unit_id,
            "Tenants": list(lease.tenant_ids),
            "StartDate": lease.start_date,
            "EndDate": lease.end_date,
            "MoveInDate": lease.move_in_date,
            "Rent": lease.rent,
            "RentFrequency": lease.rent_frequency,
            "SecurityDeposit": lease.security_deposit,
            "Status": lease.status,
            "RenewalOfLeaseId": lease.renewal_of_lease_id,
            "MoveOutDate": lease.move_out_date,
            "DepositDisposition": None,
            "Overpayment": lease.overpayment,
            "CreatedAt": lease.created_at,
        }
        if lease.deposit_disposition:
            d["DepositDisposition"] = lease.deposit_disposition.model_dump()
        if include_detail:
            today = self._today()
            schedule = []
            for rc in self.config.rent_charges.values():
                if rc.lease_id == lease.id:
                    schedule.append({
                        "Id": rc.id, "LeaseId": rc.lease_id,
                        "PeriodStart": rc.period_start, "PeriodEnd": rc.period_end,
                        "DueDate": rc.due_date, "Amount": rc.amount,
                        "Status": rc.status, "PaidAmount": rc.paid_amount,
                        "GraceThrough": rc.grace_through,
                    })
            schedule.sort(key=lambda r: r["DueDate"])
            unpaid = []
            for rc in self.config.rent_charges.values():
                if rc.lease_id == lease.id and rc.status in ("Due", "Partial") and rc.amount - rc.paid_amount > 0:
                    unpaid.append({"ChargeId": rc.id, "Amount": rc.amount - rc.paid_amount, "Status": rc.status})
            for ch in self.config.charges.values():
                if ch.lease_id == lease.id and ch.status in ("Unpaid", "Partial") and ch.applied_balance > 0:
                    unpaid.append({"ChargeId": ch.id, "Amount": ch.applied_balance, "Status": ch.status})
            payments = []
            for p in self.config.payments.values():
                if p.lease_id == lease.id:
                    payments.append({
                        "Id": p.id, "Amount": p.amount, "Method": p.method,
                        "ReceivedDate": p.received_date, "Status": p.status,
                    })
            payments.sort(key=lambda x: x["ReceivedDate"])
            deadlines = [
                x for x in self._all_deadlines(today)
                if self._deadline_subject_in_lease(x, lease.id)
            ]
            d["RentSchedule"] = schedule
            d["UnpaidCharges"] = unpaid
            d["Payments"] = payments
            d["DerivedDeadlines"] = deadlines
        return d

    def _deadline_subject_in_lease(self, dl: dict, lease_id: str) -> bool:
        if dl["subject_type"] == "Lease":
            return dl["subject_id"] == lease_id
        if dl["subject_type"] == "RentCharge":
            rc = self.config.rent_charges.get(dl["subject_id"])
            return bool(rc and rc.lease_id == lease_id)
        if dl["subject_type"] == "Charge":
            ch = self.config.charges.get(dl["subject_id"])
            return bool(ch and ch.lease_id == lease_id)
        if dl["subject_type"] == "Notice":
            n = self.config.notices.get(dl["subject_id"])
            return bool(n and n.lease_id == lease_id)
        if dl["subject_type"] == "WorkOrder":
            wo = self.config.work_orders.get(dl["subject_id"])
            if not wo:
                return False
            lease = self._get_lease(lease_id)
            return bool(lease and wo.unit_id == lease.unit_id)
        return False

    def _unit_dict(self, unit: Unit) -> dict:
        return {
            "Id": unit.id,
            "PropertyId": unit.property_id,
            "UnitNumber": unit.unit_number,
            "Status": unit.status,
            "RentStatus": unit.rent_status,
            "Beds": unit.beds,
            "Baths": unit.baths,
            "SquareFootage": unit.square_footage,
            "MarketRent": unit.market_rent,
            "CurrentLeaseId": unit.current_lease_id,
            "PhysicalAddress": unit.physical_address.model_dump(),
        }

    def _tenant_dict(self, t: Tenant) -> dict:
        return {
            "Id": t.id,
            "Firstname": t.firstname,
            "Lastname": t.lastname,
            "Email": t.email,
            "MobilePhone": t.mobile_phone,
            "Status": t.status,
            "MoveInDate": t.move_in_date,
        }

    def _vendor_dict(self, v: Vendor) -> dict:
        return {
            "Id": v.id,
            "CompanyName": v.company_name,
            "Trade": v.trade,
            "Email": v.email,
            "Phone": v.phone,
            "Status": v.status,
            "CreatedAt": v.created_at,
        }

    def _wo_dict(self, wo: WorkOrder) -> dict:
        return {
            "Id": wo.id,
            "UnitId": wo.unit_id,
            "TenantId": wo.tenant_id,
            "Description": wo.description,
            "Priority": wo.priority,
            "Status": wo.status,
            "Trade": wo.trade,
            "VendorId": wo.vendor_id,
            "EstimatedCost": wo.estimated_cost,
            "ActualCost": wo.actual_cost,
            "DueDate": wo.due_date,
            "CompletedBy": wo.completed_by,
            "ClosedAt": wo.closed_at,
            "CreatedAt": wo.created_at,
        }

    def _charge_dict(self, ch: Charge) -> dict:
        return {
            "Id": ch.id,
            "LeaseId": ch.lease_id,
            "ChargeType": ch.charge_type,
            "Amount": ch.amount,
            "PostedDate": ch.posted_date,
            "DueDate": ch.due_date,
            "Status": ch.status,
            "AppliedBalance": ch.applied_balance,
        }

    def _payment_dict(self, p: Payment) -> dict:
        return {
            "Id": p.id,
            "LeaseId": p.lease_id,
            "Amount": p.amount,
            "Method": p.method,
            "ReceivedDate": p.received_date,
            "Status": p.status,
            "Allocation": p.allocation,
            "Overpayment": p.overpayment,
            "CreatedAt": p.created_at,
        }

    def _notice_dict(self, n: Notice) -> dict:
        return {
            "Id": n.id,
            "NoticeType": n.notice_type,
            "LeaseId": n.lease_id,
            "IssuedDate": n.issued_date,
            "DatedFor": n.dated_for,
            "ResponseDue": n.response_due,
            "Status": n.status,
            "Body": n.body,
            "CreatedAt": n.created_at,
        }

    def _property_dict(self, p: Property) -> dict:
        return {
            "Id": p.id,
            "Name": p.name,
            "Address": p.address.model_dump(),
            "PropertyType": p.property_type,
            "Status": p.status,
            "UnitCount": p.unit_count,
            "CreatedAt": p.created_at,
        }

    def _paginated(self, rows: List[dict], limit: int, offset: int) -> tuple:
        total = len(rows)
        paged = rows[offset:offset + limit]
        return paged, total

    def _has_unresolved_pay_or_quit(self, lease_id: str) -> bool:
        for n in self.config.notices.values():
            if (n.lease_id == lease_id and n.notice_type == "Pay-or-Quit"
                    and n.status != "Withdrawn"):
                return True
        return False

    def _seed_default_world(self):
        """Create a small realistic fixture world so every tool can run."""
        today = self._today()
        p = Property(id=1, name="Harbor View Apartments",
                     address=Address(AddressLine1="1200 Harbor Ave", City="San Diego",
                                     State="CA", PostalCode="92101", Country="US"),
                     property_type="Apartment Building", status="Active",
                     created_at="2023-01-15")
        self.config.properties[1] = p
        self.config.property_seq = 2

        u1 = Unit(id="Unit-1", property_id=1, unit_number="101", status="Vacant",
                  rent_status="On Market", beds=1, baths=1, square_footage=600,
                  market_rent=1200.0, physical_address=p.address)
        u2 = Unit(id="Unit-2", property_id=1, unit_number="102", status="Rented",
                  rent_status="On Market", beds=2, baths=1, square_footage=920,
                  market_rent=1850.0, current_lease_id="Lease-1",
                  physical_address=p.address)
        u3 = Unit(id="Unit-3", property_id=1, unit_number="103", status="Vacant",
                  rent_status="On Market", beds=2, baths=2, square_footage=1100,
                  market_rent=2100.0, physical_address=p.address)
        self.config.units["Unit-1"] = u1
        self.config.units["Unit-2"] = u2
        self.config.units["Unit-3"] = u3
        self.config.unit_seq = 4
        p.unit_count = 3

        t1 = Tenant(id="Tenant-1", firstname="Jordan", lastname="Reese",
                    email="jordan@example.com", mobile_phone="+15551234567",
                    status="Active", move_in_date="2024-02-01", created_at="2024-01-10")
        t2 = Tenant(id="Tenant-2", firstname="Priya", lastname="Nair",
                    email="priya@example.com", mobile_phone="+15558765432",
                    status="Prospect", created_at="2025-01-15")
        self.config.tenants["Tenant-1"] = t1
        self.config.tenants["Tenant-2"] = t2
        self.config.tenant_seq = 3

        lease = Lease(id="Lease-1", unit_id="Unit-2", tenant_ids=["Tenant-1"],
                      start_date="2024-02-01", end_date="2025-01-31",
                      move_in_date="2024-02-01", rent=1850.0, rent_frequency="Monthly",
                      security_deposit=1850.0, status="Current",
                      created_at="2024-01-10",
                      move_out_date=None, overpayment=0.0)
        # Overwrite move_out_date to show deposit-return clock at move-out
        lease.move_out_date = "2025-01-31"
        lease.status = "Past"
        self.config.leases["Lease-1"] = lease
        self.config.lease_seq = 2
        # unit2's lease is already Past; per G1 the unit is Vacant with lease retained
        u2.status = "Vacant"
        u2.current_lease_id = "Lease-1"

        # Rent schedule for Lease-1 (paid Jan 2025 period remains, rest void)
        # Build full schedule then mark accordingly
        rc1 = RentCharge(id="RentCharge-1", lease_id="Lease-1",
                         period_start="2025-01-01", period_end="2025-01-31",
                         due_date="2025-01-01", amount=1850.0, status="Paid",
                         paid_amount=1850.0, grace_through="2025-01-06")
        self.config.rent_charges["RentCharge-1"] = rc1
        self.config.rent_charge_seq = 2

        # A current fixture lease for the active-late-fee workflow
        l2 = Lease(id="Lease-2", unit_id="Unit-3", tenant_ids=["Tenant-2"],
                   start_date="2025-01-15", end_date="2025-12-31",
                   move_in_date="2025-01-15", rent=2100.0, rent_frequency="Monthly",
                   security_deposit=2100.0, status="Current",
                   created_at="2025-01-05", overpayment=0.0)
        self.config.leases["Lease-2"] = l2
        self.config.lease_seq = 3
        u3.current_lease_id = "Lease-2"
        u3.status = "Rented"
        t2.status = "Active"
        t2.move_in_date = "2025-01-15"

        rc2 = RentCharge(id="RentCharge-2", lease_id="Lease-2",
                         period_start="2025-01-15", period_end="2025-01-31",
                         due_date="2025-01-15", amount=2100.0, status="Paid",
                         paid_amount=2100.0, grace_through="2025-01-20")
        rc3 = RentCharge(id="RentCharge-3", lease_id="Lease-2",
                         period_start="2025-02-01", period_end="2025-02-28",
                         due_date="2025-02-01", amount=2100.0, status="Due",
                         paid_amount=0.0, grace_through="2025-02-06")
        rc4 = RentCharge(id="RentCharge-4", lease_id="Lease-2",
                         period_start="2025-03-01", period_end="2025-03-31",
                         due_date="2025-03-01", amount=2100.0, status="Due",
                         paid_amount=0.0, grace_through="2025-03-06")
        self.config.rent_charges["RentCharge-2"] = rc2
        self.config.rent_charges["RentCharge-3"] = rc3
        self.config.rent_charges["RentCharge-4"] = rc4
        self.config.rent_charge_seq = 5

        v = Vendor(id="Vendor-1", company_name="Quick Plumbing", trade="Plumbing",
                   email="service@quickplumbing.com", phone="+15553211234",
                   status="Active", created_at="2024-03-01")
        self.config.vendors["Vendor-1"] = v
        self.config.vendor_seq = 2

        self._recompute_unit_counts()

    def _recompute_unit_counts(self):
        for prop in self.config.properties.values():
            prop.unit_count = sum(1 for u in self.config.units.values()
                                  if u.property_id == prop.id)

    def _error(self, etype: str, message: str) -> dict:
        return {
            "success": False,
            "Message": message,
            "ErrorType": etype,
            "ErrorCode": etype.upper().replace(" ", "_"),
        }

    # ---------------------------------------------------------------- tools

    @tool
    def get_desk_profile(self) -> dict:
        """Return the desk identity, policy windows, and today's clock date.

        Returns:
            Dictionary with CompanyName, CompanyId, BaseCurrency, PolicyWindows,
            Jurisdiction, and Today.
        """
        return {
            "CompanyName": self.config.profile.company_name,
            "CompanyId": self.config.profile.company_id,
            "BaseCurrency": self.config.profile.base_currency,
            "PolicyWindows": self.config.profile.policy_windows.model_dump(),
            "Jurisdiction": self.config.profile.jurisdiction,
            "Today": self._today(),
        }

    @tool
    def get_reference_data(self, table: str, filter: Optional[str] = None) -> dict:
        """Return rows from a supported reference table, optionally filtered.

        Args:
            table: Reference table name.
            filter: Optional substring filter on row values.

        Returns:
            List of reference rows with Value and Code.
        """
        if table not in REFERENCE_TABLES:
            return self._error("UnknownReferenceTable", "Unknown reference table.")
        return self._reference_rows(REFERENCE_TABLES[table], filter)

    @tool
    def list_properties(self, property_type: Optional[str] = None,
                        status: Optional[str] = None,
                        limit: int = 25, offset: int = 0) -> dict:
        """Enumerate the managed properties.

        Args:
            property_type: Filter by property type.
            status: Filter by status (Active/On-Course-Hold).
            limit: Maximum rows returned.
            offset: Row offset.

        Returns:
            Dict with Rows and pagination headers.
        """
        rows = []
        for p in self.config.properties.values():
            if property_type and p.property_type != property_type:
                continue
            if status and p.status != status:
                continue
            rows.append(self._property_dict(p))
        rows.sort(key=lambda x: x["Id"])
        paged, total = self._paginated(rows, limit, offset)
        return {"Rows": paged, "Total": total, "Limit": limit, "Offset": offset}

    @tool
    def create_property(self, name: str, address: dict, property_type: str,
                        status: str = "Active") -> dict:
        """Onboard a building into the portfolio.

        Args:
            name: Name of the property.
            address: Address dict with AddressLine1, City, State, PostalCode, Country.
            property_type: One of the property_types reference values.
            status: Active or On-Course-Hold.

        Returns:
            The created Property dictionary.
        """
        if (not name or not address or not address.get("AddressLine1")
                or not address.get("City") or not address.get("State")
                or not address.get("PostalCode")):
            return self._error("AddressValidation", "Invalid address provided.")
        if property_type not in PROPERTY_TYPES:
            return self._error("AddressValidation", "Invalid property type.")
        if status not in PROPERTY_STATUS:
            status = "Active"
        pid = self.config.property_seq
        self.config.property_seq += 1
        p = Property(id=pid, name=name, address=Address(**address),
                     property_type=property_type, status=status,
                     created_at=self._now())
        self.config.properties[pid] = p
        self._recompute_unit_counts()
        return self._property_dict(p)

    @tool
    def list_units(self, property_id: Optional[int] = None,
                   status: Optional[str] = None,
                   current_lease_id: Optional[str] = None,
                   limit: int = 25, offset: int = 0) -> dict:
        """Enumerate units across the portfolio.

        Args:
            property_id: Filter by owning property.
            status: Filter by unit status.
            current_lease_id: Filter by active lease.
            limit: Maximum rows returned.
            offset: Row offset.

        Returns:
            Dict with Rows and pagination headers.
        """
        rows = []
        for u in self.config.units.values():
            if property_id is not None and u.property_id != property_id:
                continue
            if status and u.status != status:
                continue
            if current_lease_id and u.current_lease_id != current_lease_id:
                continue
            rows.append(self._unit_dict(u))
        rows.sort(key=lambda x: x["Id"])
        paged, total = self._paginated(rows, limit, offset)
        return {"Rows": paged, "Total": total, "Limit": limit, "Offset": offset}

    @tool
    def get_unit(self, id: str) -> dict:
        """Return full unit detail.

        Args:
            id: Unit identifier.

        Returns:
            The full Unit dictionary.
        """
        u = self._get_unit(id)
        if u is None:
            return self._error("UnitNotFound", "The requested unit was not found.")
        return self._unit_dict(u)

    @tool
    def create_unit(self, property_id: int, unit_number: str, beds: int, baths: int,
                    square_footage: int, market_rent: float, status: str = "Vacant") -> dict:
        """Seed a vacant unit in a property.

        Args:
            property_id: Owning property id.
            unit_number: Unit label, unique within the property.
            beds: Number of bedrooms.
            baths: Number of bathrooms.
            square_footage: Area in square feet.
            market_rent: USD market rent.
            status: Vacant, Off Market, or Ready.

        Returns:
            The created Unit dictionary.
        """
        if status not in ("Vacant", "Off Market", "Ready"):
            return self._error("InvalidStatus", "Invalid starting unit status.")
        if beds < 0 or baths < 0 or square_footage < 0 or market_rent < 0:
            return self._error("InvalidStatus", "Beds, baths, square_footage and market_rent must be non-negative.")
        prop = self.config.properties.get(property_id)
        if prop is None:
            return self._error("AddressValidation", "Property not found.")
        for u in self.config.units.values():
            if u.property_id == property_id and u.unit_number == unit_number:
                return self._error("DuplicateUnitNumber",
                                   "Unit number already exists in this property.")
        num = self._alloc("Unit-", "unit_seq")
        uid = f"Unit-{num}"
        unit = Unit(id=uid, property_id=property_id, unit_number=unit_number,
                    status=status, rent_status="On Market", beds=beds, baths=baths,
                    square_footage=square_footage, market_rent=market_rent,
                    current_lease_id=None, physical_address=prop.address)
        self.config.units[uid] = unit
        self._recompute_unit_counts()
        return self._unit_dict(unit)

    @tool
    def list_tenants(self, status: Optional[str] = None,
                     lease_id: Optional[str] = None, search: Optional[str] = None,
                     limit: int = 25, offset: int = 0) -> dict:
        """Enumerate tenants.

        Args:
            status: Filter by tenant status.
            lease_id: Filter to tenants on a given lease.
            search: Substring search on name or email.
            limit: Maximum rows returned.
            offset: Row offset.

        Returns:
            Dict with Rows and pagination headers.
        """
        lease_tenants = set()
        if lease_id:
            lease = self._get_lease(lease_id)
            if lease:
                lease_tenants = set(lease.tenant_ids)
        rows = []
        for t in self.config.tenants.values():
            if status and t.status != status:
                continue
            if lease_id and t.id not in lease_tenants:
                continue
            if search:
                hay = f"{t.firstname} {t.lastname} {t.email}".lower()
                if search.lower() not in hay:
                    continue
            rows.append(self._tenant_dict(t))
        rows.sort(key=lambda x: x["Id"])
        paged, total = self._paginated(rows, limit, offset)
        return {"Rows": paged, "Total": total, "Limit": limit, "Offset": offset}

    @tool
    def create_tenant(self, firstname: str, lastname: str, email: str,
                      mobile_phone: str = "", status: str = "Prospect") -> dict:
        """Onboard a tenant.

        Args:
            firstname: First name.
            lastname: Last name.
            email: Email address.
            mobile_phone: Phone in E.164 format.
            status: Prospect, Pending, or Active.

        Returns:
            The created Tenant dictionary.
        """
        if not self._valid_email(email):
            return self._error("InvalidEmail", "Invalid email address.")
        if status not in ("Prospect", "Pending", "Active"):
            status = "Prospect"
        num = self._alloc("Tenant-", "tenant_seq")
        tid = f"Tenant-{num}"
        move_in = None
        if status == "Active":
            move_in = self._today()
        t = Tenant(id=tid, firstname=firstname, lastname=lastname, email=email,
                   mobile_phone=mobile_phone, status=status, move_in_date=move_in,
                   created_at=self._now())
        self.config.tenants[tid] = t
        return self._tenant_dict(t)

    @staticmethod
    def _valid_email(email: str) -> bool:
        return bool(re.match(r"^[^@\s]+@[^@\s]+\.[^@\s]+$", email))

    @tool
    def list_leases(self, unit_id: Optional[str] = None, status: Optional[str] = None,
                    tenant_id: Optional[str] = None,
                    limit: int = 25, offset: int = 0) -> dict:
        """Enumerate leases.

        Args:
            unit_id: Filter by unit.
            status: Filter by lease status.
            tenant_id: Filter by tenant.
            limit: Maximum rows returned.
            offset: Row offset.

        Returns:
            Dict with Rows and pagination headers.
        """
        rows = []
        for lease in self.config.leases.values():
            if unit_id and lease.unit_id != unit_id:
                continue
            if status and lease.status != status:
                continue
            if tenant_id and tenant_id not in lease.tenant_ids:
                continue
            rows.append(self._lease_dict(lease))
        rows.sort(key=lambda x: x["Id"])
        paged, total = self._paginated(rows, limit, offset)
        return {"Rows": paged, "Total": total, "Limit": limit, "Offset": offset}

    @tool
    def get_lease(self, id: str) -> dict:
        """Return the full lease with embedded schedule, charges, payments, deadlines.

        Args:
            id: Lease identifier.

        Returns:
            The full Lease dictionary with detail.
        """
        lease = self._get_lease(id)
        if lease is None:
            return self._error("LeaseNotFound", "The requested lease was not found.")
        return self._lease_dict(lease, include_detail=True)

    @tool
    def create_lease(self, unit_id: str, tenant_ids: list, start_date: str,
                     end_date: str, move_in_date: str, rent: float,
                     rent_frequency: str = "Monthly",
                     security_deposit: float = 0.0) -> dict:
        """Create a Current lease on a vacant unit.

        Args:
            unit_id: Unit identifier; must be Vacant.
            tenant_ids: Tenant identifiers; none may be on a Current lease.
            start_date: ISO lease start date.
            end_date: ISO lease end date.
            move_in_date: ISO move-in date.
            rent: Base monthly rent in USD.
            rent_frequency: Monthly, Semi-Monthly, Weekly, or Quarterly.
            security_deposit: USD security deposit.

        Returns:
            The created Lease dictionary with its first late-fee deadline.
        """
        tenant_ids = list(tenant_ids) if tenant_ids else []
        unit = self._get_unit(unit_id)
        if unit is None:
            return self._error("UnitOccupied", "Unit not found.")
        if unit.status != "Vacant" or unit.current_lease_id:
            return self._error("UnitOccupied", "Unit is already occupied.")
        if rent_frequency not in RENT_FREQUENCIES:
            return self._error("InvalidDateRange", "Invalid rent frequency.")
        if rent < 0 or security_deposit < 0:
            return self._error("InvalidDateRange", "Invalid monetary value.")
        try:
            s = self._parse(start_date)
            e = self._parse(end_date)
            m = self._parse(move_in_date)
        except ValueError:
            return self._error("InvalidDateRange", "Invalid date range.")
        if e < s or m < s:
            return self._error("InvalidDateRange", "Invalid date range.")
        # deposit cap
        if security_deposit > rent * self._policy("max_deposit_months"):
            return self._error("DepositExceedsLimits", "Security deposit exceeds policy limits.")
        if not tenant_ids:
            return self._error("InvalidDateRange", "At least one tenant required.")
        # tenant conflict
        for tid in tenant_ids:
            t = self.config.tenants.get(tid)
            if t is None:
                return self._error("TenantConflict", f"Tenant {tid} not found.")
            for other in self.config.leases.values():
                if other.status == "Current" and tid in other.tenant_ids:
                    return self._error("TenantConflict",
                                       f"Tenant {tid} is on a current lease.")
        num = self._alloc("Lease-", "lease_seq")
        lid = f"Lease-{num}"
        lease = Lease(id=lid, unit_id=unit_id, tenant_ids=tenant_ids,
                      start_date=start_date, end_date=end_date, move_in_date=move_in_date,
                      rent=rent, rent_frequency=rent_frequency,
                      security_deposit=security_deposit, status="Current",
                      created_at=self._now(), overpayment=0.0)
        self.config.leases[lid] = lease
        self._build_rent_charges(lease)
        # flip unit and tenants
        unit.status = "Rented"
        unit.current_lease_id = lid
        for tid in tenant_ids:
            t = self.config.tenants[tid]
            t.status = "Active"
            t.move_in_date = move_in_date
        # first late-fee deadline
        deadlines = self._late_fee_deadlines(lease, self._today())
        return {
            "Id": lid,
            "UnitId": unit_id,
            "Tenants": list(tenant_ids),
            "StartDate": start_date,
            "EndDate": end_date,
            "MoveInDate": move_in_date,
            "Rent": rent,
            "RentFrequency": rent_frequency,
            "SecurityDeposit": security_deposit,
            "Status": "Current",
            "CreatedAt": self._now(),
            "Deadlines": deadlines,
        }

    @tool
    def renew_lease(self, lease_id: str, new_end_date: str, new_rent: float,
                    rent_frequency: str = "Monthly") -> dict:
        """Close a Current lease as Past and open a linked renewal.

        Args:
            lease_id: Current lease to renew.
            new_end_date: ISO end date of the renewal.
            new_rent: USD rent for the renewal term.
            rent_frequency: Renewal frequency.

        Returns:
            The new Lease dictionary.
        """
        lease = self._get_lease(lease_id)
        if lease is None or lease.status != "Current":
            return self._error("LeaseNotCurrent", "Lease is not currently active.")
        if self._has_unresolved_pay_or_quit(lease_id):
            return self._error("LeaseNotCurrent",
                               "Unresolved Pay-or-Quit notice blocks renewal.")
        unit = self._get_unit(lease.unit_id)
        if rent_frequency not in RENT_FREQUENCIES:
            return self._error("InvalidDateRange", "Invalid rent frequency.")
        if new_rent < 0:
            return self._error("InvalidDateRange", "Invalid rent value.")
        try:
            e = self._parse(new_end_date)
            s = self._parse(lease.end_date)
        except ValueError:
            return self._error("InvalidDateRange", "Invalid date range.")
        if e <= s:
            return self._error("InvalidDateRange", "Invalid date range.")
        new_start = self._add_days(lease.end_date, 1)
        new_movein = self._add_days(lease.move_out_date, 1) if lease.move_out_date else new_start
        num = self._alloc("Lease-", "lease_seq")
        new_id = f"Lease-{num}"

        # close old as Past, if it had no move_out (auto renewal scenario)
        old_was_moved = lease.move_out_date is not None
        if not old_was_moved:
            lease.status = "Past"
        else:
            # renewal after move-out shouldn't happen; refuse
            return self._error("LeaseNotCurrent", "Lease has a move-out date; cannot renew.")
        unit.status = "Rented"

        new_lease = Lease(id=new_id, unit_id=lease.unit_id,
                          tenant_ids=list(lease.tenant_ids),
                          start_date=new_start, end_date=new_end_date,
                          move_in_date=new_movein, rent=new_rent,
                          rent_frequency=rent_frequency,
                          security_deposit=new_rent,
                          status="Current", renewal_of_lease_id=lease_id,
                          created_at=self._now(), overpayment=0.0)
        self.config.leases[new_id] = new_lease
        self._build_rent_charges(new_lease)
        unit.current_lease_id = new_id
        return {
            "Id": new_id,
            "UnitId": lease.unit_id,
            "RenewalOfLeaseId": lease_id,
            "Status": "Current",
            "StartDate": new_start,
            "EndDate": new_end_date,
            "MoveInDate": new_movein,
            "Rent": new_rent,
            "RentFrequency": rent_frequency,
            "SecurityDeposit": new_rent,
            "CreatedAt": self._now(),
        }

    @tool
    def list_rent_schedule(self, lease_id: str, due_from: Optional[str] = None,
                           due_to: Optional[str] = None,
                           limit: int = 25, offset: int = 0) -> dict:
        """Enumerate the rent charges of a lease.

        Args:
            lease_id: Owning lease id.
            due_from: Earliest ISO due date.
            due_to: Latest ISO due date.
            limit: Maximum rows returned.
            offset: Row offset.

        Returns:
            Dict with Rows and pagination headers.
        """
        rows = []
        for rc in self.config.rent_charges.values():
            if rc.lease_id != lease_id:
                continue
            if due_from and rc.due_date < due_from:
                continue
            if due_to and rc.due_date > due_to:
                continue
            rows.append({
                "Id": rc.id, "LeaseId": rc.lease_id,
                "PeriodStart": rc.period_start, "PeriodEnd": rc.period_end,
                "DueDate": rc.due_date, "Amount": rc.amount,
                "Status": rc.status, "PaidAmount": rc.paid_amount,
                "GraceThrough": rc.grace_through,
            })
        rows.sort(key=lambda x: x["DueDate"])
        paged, total = self._paginated(rows, limit, offset)
        return {"Rows": paged, "Total": total, "Limit": limit, "Offset": offset}

    @tool
    def create_charge(self, lease_id: str, charge_type: str, amount: float,
                      posted_date: str, due_date: Optional[str] = None) -> dict:
        """Post a one-time charge to a lease.

        Args:
            lease_id: Owning lease id.
            charge_type: One of the charge_types reference values.
            amount: USD amount.
            posted_date: ISO date posted.
            due_date: ISO due date; defaults to posted_date.

        Returns:
            The created Charge dictionary.
        """
        lease = self._get_lease(lease_id)
        if lease is None:
            return self._error("ChargeTypeInvalid", "Lease not found.")
        if charge_type not in CHARGE_TYPES:
            return self._error("ChargeTypeInvalid", "Charge type is invalid.")
        if amount < 0:
            return self._error("ChargeTypeInvalid", "Amount must be non-negative.")
        if not due_date:
            due_date = posted_date
        try:
            self._parse(posted_date)
            self._parse(due_date)
        except ValueError:
            return self._error("ChargeTypeInvalid", "Invalid date.")
        if charge_type == "Late Fee":
            # find an overdue rent charge past grace
            overdue = None
            for rc in self.config.rent_charges.values():
                if rc.lease_id == lease_id and rc.status == "Due":
                    if rc.grace_through < posted_date:
                        overdue = rc
                        break
            if overdue is None:
                return self._error("LateFeeNotYetDue",
                                   "Late fee not yet due; grace period has not lapsed.")
            cap = lease.rent * self._policy("late_fee_cap_percent") / 100.0
            if amount > cap + 1e-9:
                return self._error("LateFeeCapExceeded", "Late fee exceeds policy cap.")
        num = self._alloc("Charge-", "charge_seq")
        cid = f"Charge-{num}"
        ch = Charge(id=cid, lease_id=lease_id, charge_type=charge_type,
                    amount=amount, posted_date=posted_date, due_date=due_date,
                    status="Unpaid", applied_balance=amount)
        self.config.charges[cid] = ch
        return self._charge_dict(ch)

    @tool
    def list_charges(self, lease_id: Optional[str] = None, status: Optional[str] = None,
                     charge_type: Optional[str] = None, due_before: Optional[str] = None,
                     limit: int = 25, offset: int = 0) -> dict:
        """Enumerate one-time charges.

        Args:
            lease_id: Filter by lease.
            status: Filter by status.
            charge_type: Filter by charge type.
            due_before: Only rows due on/before this ISO date.
            limit: Maximum rows returned.
            offset: Row offset.

        Returns:
            Dict with Rows and pagination headers.
        """
        rows = [(ch.id, self._charge_dict(ch)) for ch in self.config.charges.values()
                if (not lease_id or ch.lease_id == lease_id)
                and (not status or ch.status == status)
                and (not charge_type or ch.charge_type == charge_type)
                and (not due_before or ch.due_date <= due_before)]
        rows.sort(key=lambda x: x[1]["DueDate"])
        rows = [r[1] for r in rows]
        paged, total = self._paginated(rows, limit, offset)
        return {"Rows": paged, "Total": total, "Limit": limit, "Offset": offset}

    @tool
    def get_charge(self, id: str) -> dict:
        """Return a single charge detail.

        Args:
            id: Charge identifier.

        Returns:
            The Charge dictionary.
        """
        ch = self.config.charges.get(id)
        if ch is None:
            return self._error("ChargeNotFound", "The requested charge was not found.")
        return self._charge_dict(ch)

    @tool
    def record_payment(self, lease_id: str, amount: float, method: str,
                       received_date: str, allocation: Optional[list] = None) -> dict:
        """Record money received and settle outstanding charges.

        Args:
            lease_id: Owning lease id.
            amount: USD received.
            method: Payment method reference value.
            received_date: ISO date received.
            allocation: Explicit allocations [{charge_id, amount}] or null.

        Returns:
            Dict with Payment id, allocation, overpayment, and updated statuses.
        """
        lease = self._get_lease(lease_id)
        if lease is None:
            return self._error("NoOutstandingCharges", "Lease not found.")
        if method not in PAYMENT_METHODS:
            return self._error("NoOutstandingCharges", "Invalid payment method.")
        if amount <= 0:
            return self._error("NoOutstandingCharges", "Payment amount must be positive.")
        try:
            self._parse(received_date)
        except ValueError:
            return self._error("NoOutstandingCharges", "Invalid date.")
        outstanding = self._outstanding_charges(lease)
        if not outstanding:
            return self._error("NoOutstandingCharges", "No outstanding charges.")

        # Build the effective allocation; the new payment's own allocations (sum == amount)
        # are kept distinct from credits drawn from any stored overpayment.
        credit_map = {}
        if allocation is not None:
            # validate allocation
            if not isinstance(allocation, list) or not allocation:
                return self._error("AllocationMismatch", "Invalid allocation.")
            total_alloc = 0.0
            for a in allocation:
                if not isinstance(a, dict):
                    return self._error("AllocationMismatch", "Invalid allocation entry.")
                cid = a.get("charge_id")
                amt = float(a.get("amount", 0))
                total_alloc += amt
                if not any(x[1] == cid for x in outstanding):
                    return self._error("AllocationMismatch", f"Charge {cid} not outstanding.")
            if abs(total_alloc - amount) > 1e-9:
                return self._error("AllocationMismatch",
                                   "Allocation sum must equal payment amount.")
            alloc = [(a.get("charge_id"), float(a.get("amount", 0))) for a in allocation]
            overp_remaining = lease.overpayment  # stored overpayment untouched this path
        else:
            # default oldest-due-first; stored overpayment offsets the oldest due first (G9)
            overp_remaining = lease.overpayment
            effective = []
            for _, cid, _, bal in outstanding:
                if overp_remaining > 1e-9:
                    take = min(overp_remaining, bal)
                    credit_map[cid] = credit_map.get(cid, 0.0) + take
                    bal = round(bal - take, 2)
                    overp_remaining = round(overp_remaining - take, 2)
                if bal > 1e-9:
                    effective.append((cid, bal))
            remaining = amount
            alloc = []
            for cid, bal in effective:
                take = min(remaining, bal)
                if take > 1e-9:
                    alloc.append((cid, take))
                    remaining -= take
                    if remaining <= 1e-9:
                        break

        total_alloc_amount = sum(x[1] for x in alloc)
        overpayment = max(0.0, amount - total_alloc_amount)

        num = self._alloc("Payment-", "payment_seq")
        pid = f"Payment-{num}"
        updated = []

        # Apply the new payment's own allocations against charges
        for cid, amt in alloc:
            rc = self.config.rent_charges.get(cid)
            if rc is not None:
                rc.paid_amount = round(rc.paid_amount + amt, 2)
                if rc.amount - rc.paid_amount <= 1e-9:
                    rc.paid_amount = rc.amount
                    rc.status = "Paid"
                else:
                    rc.status = "Partial"
                updated.append({"ChargeId": cid, "Status": rc.status})
            else:
                ch = self.config.charges.get(cid)
                if ch is not None:
                    ch.applied_balance = round(ch.applied_balance - amt, 2)
                    if ch.applied_balance <= 1e-9:
                        ch.applied_balance = 0.0
                        ch.status = "Paid"
                    else:
                        ch.status = "Partial"
                    updated.append({"ChargeId": cid, "Status": ch.status})

        # Apply prior overpayment credits against charges (separate from payment allocation)
        for cid, amt in credit_map.items():
            rc = self.config.rent_charges.get(cid)
            if rc is not None:
                rc.paid_amount = round(rc.paid_amount + amt, 2)
                if rc.amount - rc.paid_amount <= 1e-9:
                    rc.paid_amount = rc.amount
                    rc.status = "Paid"
                else:
                    rc.status = "Partial"
            else:
                ch = self.config.charges.get(cid)
                if ch is not None:
                    ch.applied_balance = round(ch.applied_balance - amt, 2)
                    if ch.applied_balance <= 1e-9:
                        ch.applied_balance = 0.0
                        ch.status = "Paid"
                    else:
                        ch.status = "Partial"

        # Carry forward the unconsumed stored overpayment plus any new overpayment
        lease.overpayment = round(overp_remaining + overpayment, 2)

        # Store payment with ONLY its own allocations (sum == amount)
        alloc_out = [{"ChargeId": cid, "Amount": amt} for cid, amt in alloc]
        payment = Payment(id=pid, lease_id=lease_id, amount=amount, method=method,
                          received_date=received_date, allocation=alloc_out,
                          overpayment=lease.overpayment, status="Posted",
                          created_at=self._now())
        self.config.payments[pid] = payment
        return {
            "Id": pid,
            "LeaseId": lease_id,
            "Amount": amount,
            "Method": method,
            "ReceivedDate": received_date,
            "Status": "Posted",
            "Allocation": alloc_out,
            "Overpayment": lease.overpayment,
            "UpdatedChargeStatuses": updated,
        }

    @tool
    def list_payments(self, lease_id: Optional[str] = None, status: Optional[str] = None,
                      received_from: Optional[str] = None, received_to: Optional[str] = None,
                      limit: int = 25, offset: int = 0) -> dict:
        """Enumerate payments.

        Args:
            lease_id: Filter by lease.
            status: Filter by status.
            received_from: Earliest ISO received date.
            received_to: Latest ISO received date.
            limit: Maximum rows returned.
            offset: Row offset.

        Returns:
            Dict with Rows and pagination headers.
        """
        rows = []
        for p in self.config.payments.values():
            if lease_id and p.lease_id != lease_id:
                continue
            if status and p.status != status:
                continue
            if received_from and p.received_date < received_from:
                continue
            if received_to and p.received_date > received_to:
                continue
            rows.append(self._payment_dict(p))
        rows.sort(key=lambda x: x["ReceivedDate"])
        paged, total = self._paginated(rows, limit, offset)
        return {"Rows": paged, "Total": total, "Limit": limit, "Offset": offset}

    @tool
    def process_move_out(self, lease_id: str, move_out_date: str) -> dict:
        """Execute a tenant's move-out.

        Args:
            lease_id: Lease to move out.
            move_out_date: ISO move-out date; must not be in the future.

        Returns:
            The move-out summary with deposit_due.
        """
        lease = self._get_lease(lease_id)
        if lease is None or lease.status != "Current":
            return self._error("LeaseNotCurrent", "Lease is not currently active.")
        try:
            mo = self._parse(move_out_date)
        except ValueError:
            return self._error("MoveOutDateInFuture", "Invalid move-out date.")
        if mo > self._parse(self._today()):
            return self._error("MoveOutDateInFuture", "Move-out date cannot be in the future.")

        unit = self._get_unit(lease.unit_id)
        # void future unfilled rent charges (periods starting after move-out)
        remaining = 0.0
        for rc in self.config.rent_charges.values():
            if rc.lease_id != lease_id:
                continue
            if rc.status in ("Due", "Partial") and rc.amount - rc.paid_amount > 0:
                if rc.period_start > move_out_date:
                    rc.status = "Void"
                else:
                    remaining += rc.amount - rc.paid_amount
        # remaining unpaid charge balances
        unpaid_moveout = 0.0
        for ch in self.config.charges.values():
            if ch.lease_id == lease_id and ch.status in ("Unpaid", "Partial") \
                    and ch.applied_balance > 0 and ch.charge_type != "Move-out":
                remaining += ch.applied_balance
        # post move-out charge for remaining balance
        moveout_charge = None
        if remaining > 1e-9:
            num = self._alloc("Charge-", "charge_seq")
            cid = f"Charge-{num}"
            moveout_charge = Charge(id=cid, lease_id=lease_id, charge_type="Move-out",
                                    amount=round(remaining, 2), posted_date=move_out_date,
                                    due_date=move_out_date, status="Unpaid",
                                    applied_balance=round(remaining, 2))
            self.config.charges[cid] = moveout_charge
        lease.status = "Past"
        lease.move_out_date = move_out_date
        unit.status = "Vacant"
        # current_lease_id retained until deposit disposition resolved (G1)
        for tid in lease.tenant_ids:
            t = self.config.tenants.get(tid)
            if t:
                t.status = "Former"
        # start deposit-return clock
        deposit_due = self._add_days(move_out_date, self._policy("deposit_return_days"))
        return {
            "LeaseId": lease_id,
            "Status": "Past",
            "MoveOutDate": move_out_date,
            "UnitId": lease.unit_id,
            "UnitStatus": "Vacant",
            "TenantStatuses": [{"TenantId": t, "Status": "Former"} for t in lease.tenant_ids],
            "MoveOutCharge": self._charge_dict(moveout_charge) if moveout_charge else None,
            "DepositDue": deposit_due,
            "DepositReturnDays": self._policy("deposit_return_days"),
        }

    @tool
    def return_security_deposit(self, lease_id: str, deductions: Optional[list],
                                refund_amount: float, refund_method: str) -> dict:
        """Close the deposit disposition.

        Args:
            lease_id: Closed lease id.
            deductions: Itemized deductions [{charge_type, amount, note}].
            refund_amount: USD refund to return.
            refund_method: Refund payment method.

        Returns:
            DepositDisposition summary with days used.
        """
        lease = self._get_lease(lease_id)
        if lease is None:
            return self._error("DepositAlreadyReturned", "Lease not found.")
        if lease.deposit_disposition is not None:
            return self._error("DepositAlreadyReturned", "Deposit was already returned.")
        if lease.move_out_date is None:
            return self._error("DepositAlreadyReturned", "Lease has not been moved out.")
        if refund_method not in PAYMENT_METHODS:
            return self._error("DepositAlreadyReturned", "Invalid refund method.")
        deductions = deductions or []
        for d in deductions:
            if not isinstance(d, dict):
                return self._error("DepositAlreadyReturned", "Invalid deductions entry.")
        total_deductions = sum(float(d.get("amount", 0)) for d in deductions)
        if refund_amount < 0 or total_deductions < 0:
            return self._error("DepositAlreadyReturned", "Invalid amounts.")
        # deduction + refund must equal deposit (G4)
        if abs((total_deductions + refund_amount) - lease.security_deposit) > 1e-9:
            return self._error("DeductionsExceedDeposit",
                               "Deductions and refund must equal security deposit.")
        if total_deductions > lease.security_deposit + 1e-9:
            return self._error("DeductionsExceedDeposit", "Deductions exceed security deposit.")

        today = self._today()
        move_out = self._parse(lease.move_out_date)
        days_used = (self._parse(today) - move_out).days

        # apply itemized deductions against actual outstanding charges (G4)
        def _next_outstanding():
            for rc in self.config.rent_charges.values():
                if rc.lease_id == lease_id and rc.status in ("Due", "Partial") \
                        and rc.amount - rc.paid_amount > 0:
                    return ("rc", rc)
            for ch in self.config.charges.values():
                if ch.lease_id == lease_id and ch.status in ("Unpaid", "Partial") \
                        and ch.applied_balance > 0:
                    return ("ch", ch)
            return None

        deduction_rows = []
        for d in deductions:
            amount = float(d.get("amount", 0))
            if amount <= 0:
                continue
            remaining_ded = amount
            while remaining_ded > 1e-9:
                target = _next_outstanding()
                if target is None:
                    break
                kind, rec = target
                if kind == "rc":
                    bal = rec.amount - rec.paid_amount
                    take = min(remaining_ded, bal)
                    rec.paid_amount = round(rec.paid_amount + take, 2)
                    if rec.amount - rec.paid_amount <= 1e-9:
                        rec.paid_amount = rec.amount
                        rec.status = "Paid"
                    else:
                        rec.status = "Partial"
                else:
                    bal = rec.applied_balance
                    take = min(remaining_ded, bal)
                    rec.applied_balance = round(rec.applied_balance - take, 2)
                    if rec.applied_balance <= 1e-9:
                        rec.applied_balance = 0.0
                        rec.status = "Paid"
                    else:
                        rec.status = "Partial"
                remaining_ded = round(remaining_ded - take, 2)
            deduction_rows.append({
                "ChargeType": d.get("charge_type", "Move-out"),
                "Amount": amount, "Note": d.get("note", ""),
            })

        # void any remaining unpaid charges against the deposit (G4)
        for rc in self.config.rent_charges.values():
            if rc.lease_id == lease_id and rc.status in ("Due", "Partial") \
                    and rc.amount - rc.paid_amount > 0:
                rc.status = "Void"
        for ch in self.config.charges.values():
            if ch.lease_id == lease_id and ch.status in ("Unpaid", "Partial") \
                    and ch.applied_balance > 0:
                ch.applied_balance = 0.0
                ch.status = "Void"

        # create Refunded payment for the refund
        if refund_amount > 0:
            num = self._alloc("Payment-", "payment_seq")
            pid = f"Payment-{num}"
            payment = Payment(id=pid, lease_id=lease_id, amount=refund_amount,
                              method=refund_method, received_date=today,
                              allocation=[], overpayment=0.0, status="Refunded",
                              created_at=self._now())
            self.config.payments[pid] = payment

        lease.deposit_disposition = DepositDisposition(
            refund_amount=refund_amount, deductions=deduction_rows,
            refund_method=refund_method, returned_on=today, days_used=days_used)

        # clear unit's current_lease_id (G1)
        unit = self._get_unit(lease.unit_id)
        if unit and unit.current_lease_id == lease_id:
            unit.current_lease_id = None

        return {
            "LeaseId": lease_id,
            "SecurityDeposit": lease.security_deposit,
            "Deductions": deduction_rows,
            "RefundAmount": refund_amount,
            "RefundMethod": refund_method,
            "ReturnedOn": today,
            "DaysUsed": days_used,
            "DepositReturnDays": self._policy("deposit_return_days"),
            "DeadlineStatus": "Met",
        }

    @tool
    def list_work_orders(self, unit_id: Optional[str] = None, status: Optional[str] = None,
                         priority: Optional[str] = None, due_before: Optional[str] = None,
                         limit: int = 25, offset: int = 0) -> dict:
        """Enumerate maintenance work orders.

        Args:
            unit_id: Filter by unit.
            status: Filter by status.
            priority: Filter by priority.
            due_before: Only rows due on/before this ISO date.
            limit: Maximum rows returned.
            offset: Row offset.

        Returns:
            Dict with Rows and pagination headers.
        """
        rows = []
        for wo in self.config.work_orders.values():
            if unit_id and wo.unit_id != unit_id:
                continue
            if status and wo.status != status:
                continue
            if priority and wo.priority != priority:
                continue
            if due_before and wo.due_date > due_before:
                continue
            rows.append(self._wo_dict(wo))
        rows.sort(key=lambda x: x["DueDate"])
        paged, total = self._paginated(rows, limit, offset)
        return {"Rows": paged, "Total": total, "Limit": limit, "Offset": offset}

    @tool
    def create_work_order(self, unit_id: str, tenant_id: Optional[str], description: str,
                          priority: str = "Normal", trade: Optional[str] = None,
                          estimated_cost: float = 0.0) -> dict:
        """Open a maintenance request on an occupied unit.

        Args:
            unit_id: Unit identifier.
            tenant_id: Tenant on the unit's current lease.
            description: Description of task.
            priority: Low, Normal, High, or Emergency.
            trade: Trade reference value.
            estimated_cost: USD estimated cost.

        Returns:
            The created WorkOrder dictionary.
        """
        if priority not in WORK_ORDER_PRIORITY:
            return self._error("UnitVacant", "Invalid priority.")
        if trade not in TRADES:
            return self._error("UnitVacant", "Invalid trade.")
        if estimated_cost < 0:
            return self._error("UnitVacant", "Estimated cost must be non-negative.")
        unit = self._get_unit(unit_id)
        if unit is None:
            return self._error("UnitVacant", "Unit not found.")
        if priority != "Emergency":
            if unit.status != "Rented" or not unit.current_lease_id:
                return self._error("UnitVacant",
                                   "Cannot create non-emergency work order on a vacant unit.")
        # tenant must be on current lease
        current_lease = self._get_lease(unit.current_lease_id) if unit.current_lease_id else None
        if current_lease and tenant_id:
            if tenant_id not in current_lease.tenant_ids:
                return self._error("TenantMismatch",
                                   "Tenant is not on the unit's current lease.")
        elif not tenant_id and current_lease:
            tenant_id = current_lease.tenant_ids[0] if current_lease.tenant_ids else None
        today = self._today()
        if priority == "Emergency":
            due_date = today
        else:
            due_date = self._add_days(today, self._policy("work_order_response_days"))
        num = self._alloc("WorkOrder-", "work_order_seq")
        wid = f"WorkOrder-{num}"
        wo = WorkOrder(id=wid, unit_id=unit_id, tenant_id=tenant_id,
                       description=description, priority=priority, status="Open",
                       trade=trade, vendor_id=None, estimated_cost=estimated_cost,
                       due_date=due_date, created_at=today)
        self.config.work_orders[wid] = wo
        return self._wo_dict(wo)

    @tool
    def update_work_order_status(self, id: str, status: str,
                                 vendor_id: Optional[str] = None,
                                 actual_cost: Optional[float] = None) -> dict:
        """Advance a work order's status.

        Args:
            id: WorkOrder identifier.
            status: Target status: In Progress, Completed, or Cancelled.
            vendor_id: Vendor identifier; assigns the vendor when dispatching (In Progress); required for Completed.
            actual_cost: USD actual cost; required for Completed.

        Returns:
            The updated WorkOrder dictionary.
        """
        wo = self.config.work_orders.get(id)
        if wo is None:
            return self._error("WorkOrderNotFound", "The work order was not found.")
        cur = wo.status
        if status not in ("In Progress", "Completed", "Cancelled"):
            return self._error("InvalidTransition", "Invalid target status.")
        if cur == "Completed" or cur == "Cancelled":
            return self._error("InvalidTransition", "Work order is already closed.")
        if status == "In Progress":
            if cur != "Open":
                return self._error("InvalidTransition", "Invalid transition.")
            if vendor_id:
                vendor = self.config.vendors.get(vendor_id)
                if vendor is None:
                    return self._error("VendorRequired", "Vendor not found.")
                if vendor.status != "Active":
                    return self._error("VendorInactive", "Vendor is not active.")
                wo.vendor_id = vendor_id
            wo.status = "In Progress"
        elif status == "Completed":
            if cur not in ("In Progress", "Open"):
                return self._error("InvalidTransition", "Invalid transition.")
            if not vendor_id:
                return self._error("VendorRequired", "A vendor is required to complete the work order.")
            vendor = self.config.vendors.get(vendor_id)
            if vendor is None:
                return self._error("VendorRequired", "Vendor not found.")
            if vendor.status != "Active":
                return self._error("VendorInactive", "Vendor is not active.")
            if actual_cost is None:
                return self._error("VendorRequired", "Actual cost is required.")
            wo.status = "Completed"
            wo.vendor_id = vendor_id
            wo.completed_by = vendor_id
            wo.actual_cost = actual_cost
            wo.closed_at = self._today()
        elif status == "Cancelled":
            if cur != "Open":
                return self._error("InvalidTransition", "Only Open work orders can be cancelled.")
            wo.status = "Cancelled"
            wo.closed_at = self._today()
        return self._wo_dict(wo)

    @tool
    def list_vendors(self, trade: Optional[str] = None, status: Optional[str] = None,
                     limit: int = 25, offset: int = 0) -> dict:
        """Enumerate vendors.

        Args:
            trade: Filter by trade.
            status: Filter by status.
            limit: Maximum rows returned.
            offset: Row offset.

        Returns:
            Dict with Rows and pagination headers.
        """
        rows = []
        for v in self.config.vendors.values():
            if trade and v.trade != trade:
                continue
            if status and v.status != status:
                continue
            rows.append(self._vendor_dict(v))
        rows.sort(key=lambda x: x["Id"])
        paged, total = self._paginated(rows, limit, offset)
        return {"Rows": paged, "Total": total, "Limit": limit, "Offset": offset}

    @tool
    def create_vendor(self, company_name: str, trade: str, email: str = "",
                      phone: str = "") -> dict:
        """Onboard an Active vendor.

        Args:
            company_name: Company name.
            trade: Trade reference value.
            email: Email address.
            phone: Phone number.

        Returns:
            The created Vendor dictionary.
        """
        if trade not in TRADES:
            return self._error("DuplicateVendor", "Invalid trade.")
        for v in self.config.vendors.values():
            if v.company_name.lower() == company_name.lower():
                return self._error("DuplicateVendor",
                                   "Vendor with this company name already exists.")
        num = self._alloc("Vendor-", "vendor_seq")
        vid = f"Vendor-{num}"
        v = Vendor(id=vid, company_name=company_name, trade=trade, email=email,
                   phone=phone, status="Active", created_at=self._now())
        self.config.vendors[vid] = v
        return self._vendor_dict(v)

    @tool
    def issue_notice(self, notice_type: str, lease_id: str, issued_date: str,
                     dated_for: str, body: str = "") -> dict:
        """Issue a formal landlord-tenant notice.

        Args:
            notice_type: One of notice_types reference values.
            lease_id: Owning Current lease.
            issued_date: ISO date issued.
            dated_for: ISO date the notice is dated for.
            body: Free-text body.

        Returns:
            The created Notice dictionary with its derived deadline.
        """
        if notice_type not in NOTICE_TYPES:
            return self._error(
                "NoticeTypeInvalid",
                "Notice type is invalid. Valid notice types: " + ", ".join(NOTICE_TYPES) + ".")
        lease = self._get_lease(lease_id)
        if lease is None:
            return self._error("LeaseInactive", "Lease not found.")
        if lease.status != "Current":
            return self._error("LeaseInactive", "Lease is not currently active.")
        try:
            self._parse(issued_date)
            self._parse(dated_for)
        except ValueError:
            return self._error("NoticeTypeInvalid", "Invalid date.")
        if notice_type == "Pay-or-Quit":
            days = self._policy("pay_or_quit_days")
            consequence = "Move-out or eviction referral required before expiry"
            category = "pay_or_quit"
        elif notice_type == "Rent-Increase":
            days = self._policy("rent_increase_days")
            consequence = "Rent increase must be dated for after notice window"
            category = "rent_increase"
        elif notice_type == "Non-Renewal":
            days = self._policy("nonrenewal_days")
            consequence = "Non-renewal must be given before lease term auto-renews"
            category = "nonrenewal"
        elif notice_type == "Deposit-Disposition":
            days = self._policy("good_faith_estimate_days")
            consequence = "Good-faith estimate must precede deposit-return window"
            category = "deposit_return"
        else:  # Cure-or-Quit
            days = self._policy("pay_or_quit_days")
            consequence = "Cure the violation or quit before expiry"
            category = "pay_or_quit"
        response_due = self._add_days(dated_for, days)
        num = self._alloc("Notice-", "notice_seq")
        nid = f"Notice-{num}"
        n = Notice(id=nid, notice_type=notice_type, lease_id=lease_id,
                   issued_date=issued_date, dated_for=dated_for,
                   response_due=response_due, status="Issued", body=body,
                   created_at=issued_date)
        self.config.notices[nid] = n
        today = self._today()
        dl_days = (self._parse(response_due) - self._parse(today)).days
        if dl_days < 0:
            dl_status = "Missed"
        elif dl_days <= 2:
            dl_status = "At-Risk"
        else:
            dl_status = "Due"
        deadline = {
            "DeadlineId": self._deadline_id(),
            "Category": category,
            "SubjectType": "Notice",
            "SubjectId": nid,
            "DueAt": response_due,
            "DaysRemaining": dl_days,
            "Status": dl_status,
            "Consequence": consequence,
        }
        return {
            "Id": nid,
            "NoticeType": notice_type,
            "LeaseId": lease_id,
            "IssuedDate": issued_date,
            "DatedFor": dated_for,
            "ResponseDue": response_due,
            "Status": "Issued",
            "Body": body,
            "CreatedAt": issued_date,
            "Deadline": deadline,
        }

    @tool
    def list_notices(self, lease_id: Optional[str] = None, notice_type: Optional[str] = None,
                     status: Optional[str] = None, due_before: Optional[str] = None,
                     limit: int = 25, offset: int = 0) -> dict:
        """Enumerate notices.

        Args:
            lease_id: Filter by lease.
            notice_type: Filter by notice type.
            status: Filter by status.
            due_before: Only notices with response_due on/before this ISO date.
            limit: Maximum rows returned.
            offset: Row offset.

        Returns:
            Dict with Rows and pagination headers.
        """
        rows = []
        for n in self.config.notices.values():
            if lease_id and n.lease_id != lease_id:
                continue
            if notice_type and n.notice_type != notice_type:
                continue
            if status and n.status != status:
                continue
            if due_before and n.response_due > due_before:
                continue
            rows.append(self._notice_dict(n))
        rows.sort(key=lambda x: x["ResponseDue"])
        paged, total = self._paginated(rows, limit, offset)
        return {"Rows": paged, "Total": total, "Limit": limit, "Offset": offset}

    @tool
    def list_deadlines(self, category: Optional[str] = None,
                       subject_id: Optional[str] = None, horizon_days: int = 30,
                       include_overdue: bool = False) -> dict:
        """Produce the derived deadline inventory.

        Args:
            category: Filter by deadline category.
            subject_id: Filter by subject identifier.
            horizon_days: Only rows due within this many days from today.
            include_overdue: Whether to include overdue rows beyond horizon.

        Returns:
            List of deadline rows.
        """
        today = self._today()
        rows = self._all_deadlines(today)
        horizon_date = self._add_days(today, horizon_days)
        result = []
        for r in rows:
            if category and r["category"] != category:
                continue
            if subject_id and r["subject_id"] != subject_id:
                continue
            if not include_overdue and r["due_at"] > horizon_date:
                continue
            result.append(r)
        return {"Rows": result}

    @tool
    def check_compliance(self, as_of_date: str, horizon_days: int = 30,
                         lease_id: Optional[str] = None) -> dict:
        """Audit all statutory clocks and cross-entity rules.

        Args:
            as_of_date: ISO audit date.
            horizon_days: Audit horizon in days.
            lease_id: Optional filter to a single lease.

        Returns:
            Dict with Violations and Warnings.
        """
        try:
            asof = self._parse(as_of_date)
        except ValueError:
            return self._error("ComplianceCheckError", "Invalid as_of_date.")
        asof_str = self._fmt(asof)
        violations = []
        warnings = []
        horizon_date = self._add_days(asof_str, horizon_days)

        for lease in self.config.leases.values():
            if lease_id and lease.id != lease_id:
                continue
            # deposit return
            if lease.move_out_date and not lease.deposit_disposition:
                due = self._add_days(lease.move_out_date, self._policy("deposit_return_days"))
                days = (self._parse(due) - asof).days
                if days < 0:
                    violations.append({
                        "SubjectId": lease.id, "Category": "deposit_return",
                        "Severity": "Missed",
                        "Message": "Deposit return deadline has passed; deposit not returned.",
                        "Consequence": "Full deposit liability if not returned within 30 days",
                    })
                elif days <= horizon_days:
                    warnings.append({
                        "SubjectId": lease.id, "Category": "deposit_return",
                        "Severity": "At-Risk" if days <= 2 else "Due",
                        "Message": f"Deposit return deadline is {days} days away; deposit not yet returned.",
                        "Consequence": "Full deposit liability if not returned within 30 days",
                    })
            # late fee post-grace
            for rc in self.config.rent_charges.values():
                if rc.lease_id != lease.id or rc.status != "Due":
                    continue
                if rc.due_date <= asof_str and rc.grace_through < asof_str:
                    if rc.amount - rc.paid_amount > 0:
                        warnings.append({
                            "SubjectId": rc.id, "Category": "late_fee",
                            "Severity": "At-Risk",
                            "Message": "Late fee window has elapsed on unpaid rent; fee not yet posted.",
                            "Consequence": "Uncollected late fee",
                        })
        # pay-or-quit
        for n in self.config.notices.values():
            if lease_id and n.lease_id != lease_id:
                continue
            if n.notice_type == "Pay-or-Quit" and n.response_due < asof_str:
                violations.append({
                    "SubjectId": n.id, "Category": "pay_or_quit",
                    "Severity": "Missed",
                    "Message": "Pay-or-Quit expires; action required.",
                    "Consequence": "Eviction referral or move-out required before expiry",
                })
        # work orders
        for wo in self.config.work_orders.values():
            if wo.status in ("Completed", "Cancelled"):
                continue
            if wo.due_date <= asof_str:
                violations.append({
                    "SubjectId": wo.id, "Category": "work_order",
                    "Severity": "Missed",
                    "Message": "Work order response due; not completed.",
                    "Consequence": "Vacancy turnaround delay / tenant hardship",
                })
            elif wo.due_date <= horizon_date:
                warnings.append({
                    "SubjectId": wo.id, "Category": "work_order",
                    "Severity": "Due",
                    "Message": "Work order response deadline approaching.",
                    "Consequence": "Ensure vendor completes before due",
                })
        return {"AsOfDate": asof_str, "HorizonDays": horizon_days,
                "Violations": violations, "Warnings": warnings}


TOOL_CLASS = PropertyManagementDesk