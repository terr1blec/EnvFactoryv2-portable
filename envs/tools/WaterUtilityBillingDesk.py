"""WaterUtilityBillingDesk - meter-to-cash customer billing desk of a municipal water utility.

Covers service addresses and meters, rate classes, validated meter reads, bill
generation and reversal, payments and reversals, adjustments with supervisor
approval, late fees, the regulated termination ladder (notices, medical / hardship
holds) and payment plans, plus outbound service orders to the field-services desk.
"""

from __future__ import annotations

import re
from datetime import date, timedelta
from typing import Dict, List, Literal, Optional

from pydantic import BaseModel, Field, ValidationError

from src.utils.decorator import tool

# --------------------------------------------------------------------------------------
# Controlled vocabularies (RD-1 .. RD-15)
# --------------------------------------------------------------------------------------

REFERENCE_TABLES: Dict[str, List[str]] = {
    "account_type": [
        "RESIDENTIAL", "RESIDENTIAL_LOW_INCOME", "MULTI_FAMILY_MASTER", "COMMERCIAL",
        "INDUSTRIAL", "MUNICIPAL", "IRRIGATION", "CONSTRUCTION_TEMPORARY",
    ],
    "premise_type": [
        "SINGLE_FAMILY", "MULTI_FAMILY", "COMMERCIAL", "INDUSTRIAL", "MUNICIPAL",
        "IRRIGATION", "FIRE_LINE", "VACANT_LOT",
    ],
    "uom_code": ["CCF", "GAL", "KGAL", "MG"],
    "read_source": ["AMI", "AMR_DRIVE_BY", "FIELD", "CUSTOMER", "ESTIMATE", "OFF_CYCLE"],
    "read_type": ["ACTUAL", "ESTIMATED", "CUSTOMER", "FINAL", "OFF_CYCLE", "ADJUSTED"],
    "read_status": ["VALIDATED", "PENDING_REVIEW", "BILLED", "VOID", "REJECTED"],
    "payment_method": [
        "ACH", "CREDIT_CARD", "DEBIT_CARD", "CASH", "CHECK", "MONEY_ORDER",
        "CASHIER_CHECK", "RETURNED_CHECK_REPLACEMENT", "THIRD_PARTY_ASSISTANCE",
    ],
    "payment_channel": ["COUNTER", "MAIL", "ONLINE", "IVR", "KIOSK", "AUTOPAY", "LOCKBOX"],
    "payment_status": ["SETTLED", "PENDING", "RETURNED", "REVERSED"],
    "adjustment_reason": [
        "LEAK_ADJUSTMENT", "HIGH_BILL_REVIEW", "METER_ERROR", "BILLING_ERROR",
        "ESTIMATE_TRUED_UP", "TIME_OF_SERVICE_ERROR", "WRONG_RATE_CLASS", "GOODWILL_CREDIT",
        "LOW_INCOME_ASSISTANCE", "LIHWAP_BENEFIT", "DEPOSIT_APPLIED", "DEPOSIT_INTEREST",
        "DEPOSIT_REFUND", "NSF_REVERSAL", "COURTESY_CREDIT", "REBATE", "PENALTY_REVERSAL",
        "BANKRUPTCY_WRITE_OFF",
    ],
    "hold_type": [
        "MEDICAL_CERTIFICATION", "HARDSHIP", "LIHEAP_ENROLLED", "LIHWAP_ENROLLED",
        "BANKRUPTCY", "DISPUTE", "WEATHER_MORATORIUM", "ACTIVE_DUTY",
    ],
    "notice_type": [
        "COURTESY_REMINDER", "DELINQUENCY", "TEN_DAY", "FINAL_NOTICE", "DOOR_POSTING",
        "FIELD_DISCONNECT_REQUEST", "RESTORATION_NOTICE",
    ],
    "notice_status": [
        "ISSUED", "SERVED", "PAID_IN_FULL", "CANCELLED", "SUPPRESSED", "SHUT_OFF", "VOID",
    ],
    "notice_delivery_method": ["FIRST_CLASS_MAIL", "CERTIFIED_MAIL", "PERSONAL_SERVICE", "POSTED"],
    "service_order_type": [
        "FINAL_READ", "METER_REREAD", "METER_TEST", "METER_SWAP", "METER_SET", "METER_PULL",
        "LEAK_INVESTIGATION", "SHUT_OFF", "RESTORE_SERVICE", "AMR_REPAIR", "PRESSURE_CHECK",
        "CROSS_CONNECTION_CHECK",
    ],
    "service_order_result": [
        "READ_OBTAINED", "METER_ACCESS_DENIED", "METER_SWAPPED", "METER_DEFECTIVE",
        "LEAK_FOUND", "NO_LEAK_FOUND", "SERVICE_DISCONNECTED", "SERVICE_RESTORED",
    ],
    "transaction_type": [
        "BILL", "PAYMENT", "ADJUSTMENT", "LATE_FEE", "DEPOSIT", "DEPOSIT_INTEREST",
        "DEPOSIT_APPLIED", "RETURNED_PAYMENT", "NSF_FEE", "RECONNECT_FEE", "METER_TEST_FEE",
        "METER_SWAP_FEE", "REFUND", "BUDGET_TRUEUP", "WRITE_OFF",
    ],
    "aging_bucket": ["CREDIT", "CURRENT", "DAYS_1_30", "DAYS_31_60", "DAYS_61_90", "DAYS_OVER_90"],
    "delinquency_stage": [
        "CURRENT", "PAST_DUE", "PENALTY_ASSESSED", "NOTICE_READY", "NOTICE_ISSUED",
        "SUSPENDED", "RESTORED",
    ],
    "deadline_type": [
        "FIRST_READ_DUE", "BILL_DUE", "PENALTY_ASSESSMENT", "DELINQUENCY_NOTICE",
        "NOTICE_CUTOFF", "HEARING_RIGHTS", "HOLD_EXPIRY", "PLAN_INSTALLMENT_DUE",
        "PLAN_DEFAULT", "FINAL_BILL_REFUND", "DEPOSIT_REFUND_ELIGIBLE", "BUDGET_TRUEUP",
        "SERVICE_ORDER_APPOINTMENT",
    ],
}

SUPERVISOR_ROSTER: List[Dict[str, object]] = [
    {"code": "SUP-1042", "name": "R. Alvarez", "title": "Billing Supervisor", "limit_usd": 500.00},
    {"code": "SUP-1187", "name": "M. Okafor", "title": "Billing Supervisor", "limit_usd": 1500.00},
    {"code": "SUP-1223", "name": "J. Lindqvist", "title": "Billing Manager", "limit_usd": 5000.00},
    {"code": "SUP-1301", "name": "P. Nkemelu", "title": "Billing Manager", "limit_usd": 5000.00},
    {"code": "SUP-1355", "name": "D. Whitfield", "title": "Revenue Manager", "limit_usd": 25000.00},
]

HOLIDAYS_2026 = [
    "2026-01-01", "2026-01-19", "2026-02-16", "2026-05-25", "2026-07-03", "2026-07-04",
    "2026-09-07", "2026-10-12", "2026-11-11", "2026-11-26", "2026-12-25",
]

CHARGE_TYPES = (
    "BILL", "LATE_FEE", "NSF_FEE", "RECONNECT_FEE", "METER_TEST_FEE", "METER_SWAP_FEE",
    "MISC_CHARGE",
)
TERMINAL_NOTICE_STATUSES = ("CANCELLED", "PAID_IN_FULL", "SUPPRESSED", "SHUT_OFF", "VOID")
OPEN_ORDER_STATUSES = ("REQUESTED", "SCHEDULED", "IN_PROGRESS")
CANCELLATION_REASONS = (
    "PAID_IN_FULL", "PLAN_ENROLLED", "PROTECTED_ACCOUNT", "ERROR", "BANKRUPTCY",
    "HARDSHIP", "ACCOUNT_CLOSED", "CUSTOMER_REQUEST",
)
REASON_NOTE_REQUIRED = (
    "LEAK_ADJUSTMENT", "HIGH_BILL_REVIEW", "METER_ERROR", "BILLING_ERROR",
    "ESTIMATE_TRUED_UP", "TIME_OF_SERVICE_ERROR", "WRONG_RATE_CLASS", "GOODWILL_CREDIT",
    "LOW_INCOME_ASSISTANCE", "LIHWAP_BENEFIT", "COURTESY_CREDIT", "REBATE",
    "BANKRUPTCY_WRITE_OFF",
)

COLLECTION_KEYS: Dict[str, str] = {
    "customers": "customer_id",
    "premises": "premise_id",
    "meters": "meter_id",
    "rate_classes": "rate_class_id",
    "accounts": "account_id",
    "reads": "read_id",
    "bills": "bill_id",
    "transactions": "transaction_id",
    "payments": "payment_id",
    "adjustments": "adjustment_id",
    "notices": "notice_id",
    "holds": "hold_id",
    "plans": "plan_id",
    "service_orders": "service_order_id",
}


# --------------------------------------------------------------------------------------
# Nested value objects
# --------------------------------------------------------------------------------------

class PostalAddress(BaseModel):
    """A postal address."""

    line1: str = Field(default="", description="Street address line 1")
    line2: Optional[str] = Field(default=None, description="Street address line 2")
    city: str = Field(default="Millbrook", description="City")
    state: str = Field(default="PA", description="Two letter state code")
    postal_code: str = Field(default="17041", description="Postal code")


class ThirdPartyNotify(BaseModel):
    """Third-party notice recipient."""

    name: str = Field(default="", description="Contact name")
    address: PostalAddress = Field(default_factory=PostalAddress, description="Mailing address")
    phone: Optional[str] = Field(default=None, description="Contact phone")


class BusinessDayCalendar(BaseModel):
    """Weekend definition plus holiday list used for deadline math."""

    weekend: List[str] = Field(default=["SATURDAY", "SUNDAY"], description="Non-business weekdays")
    holidays: List[str] = Field(default=list(HOLIDAYS_2026), description="Observed holiday dates (ISO)")


class UtilityProfile(BaseModel):
    """Singleton configuration and reference layer; every window and fee is data."""

    utility_id: str = Field(default="WU-MILL-001", description="Utility identifier")
    utility_name: str = Field(default="Millbrook Water Authority", description="Legal name on bills")
    psc_jurisdiction: str = Field(default="PA", description="Commission whose termination rules apply")
    currency: str = Field(default="USD", description="ISO 4217 currency code")
    uom_default: str = Field(default="CCF", description="Default billing unit")
    billing_cycle_count: int = Field(default=21, ge=1, description="Number of read/bill routes")
    bill_due_days: int = Field(default=21, ge=1, description="Days from bill date to due date")
    late_fee_rate_percent: float = Field(default=1.5, ge=0.0, description="Monthly penalty percent")
    late_fee_grace_days: int = Field(default=21, ge=0, description="Days after due date before penalty")
    late_fee_minimum: float = Field(default=2.00, ge=0.0, description="Penalty floor in USD")
    notice_days_before_termination: int = Field(default=10, ge=0, description="Written notice lead time")
    prohibited_termination_weekdays: List[str] = Field(
        default=["FRIDAY", "SATURDAY", "SUNDAY"], description="Weekdays service may not be shut off")
    prohibited_termination_before_holiday: bool = Field(
        default=True, description="No termination the day before a holiday")
    minimum_arrearage_for_notice: float = Field(default=50.00, ge=0.0, description="Arrearage floor for a notice")
    medical_protection_days: int = Field(default=30, ge=1, description="Days protected per medical certification")
    medical_protection_max_days: int = Field(default=90, ge=0, description="Cumulative protection cap")
    moratorium_start: str = Field(default="12-01", description="Winter moratorium start (MM-DD)")
    moratorium_end: str = Field(default="03-31", description="Winter moratorium end (MM-DD)")
    moratorium_basis: List[str] = Field(
        default=["LIHEAP_ENROLLED", "LIHWAP_ENROLLED"], description="Protected classes the moratorium covers")
    reconnect_fee: float = Field(default=45.00, ge=0.0, description="Restoration charge in USD")
    returned_payment_fee: float = Field(default=25.00, ge=0.0, description="Dishonoured-payment charge")
    deposit_residential_multiplier: float = Field(default=2.0, ge=0.0, description="Residential deposit multiplier")
    deposit_commercial_months: int = Field(default=2, ge=0, description="Non-residential deposit in months of average bill")
    deposit_interest_rate_percent: float = Field(default=1.0, ge=0.0, description="Annual interest on held deposits")
    max_consecutive_estimated_reads: int = Field(default=2, ge=0, description="Consecutive estimates allowed")
    high_read_review_percent: int = Field(default=200, ge=100, description="Usage percent of trailing average flagging review")
    budget_billing_trueup_month: int = Field(default=4, ge=1, le=12, description="Month the budget true-up settles")
    plan_min_down_payment_percent: int = Field(default=25, ge=0, le=100, description="Minimum plan down payment percent")
    plan_max_installments: int = Field(default=24, ge=1, description="Maximum plan term in installments")
    adjustment_auto_approval_limit: float = Field(default=500.00, ge=0.0, description="Limit above which a supervisor code is required")
    final_bill_refund_days: int = Field(default=30, ge=0, description="Days to refund a credit balance after close")
    estimated_charge_for_unread: float = Field(default=12.00, ge=0.0, description="Default CCF assumed for an off-cycle estimate")
    business_day_calendar: BusinessDayCalendar = Field(
        default_factory=BusinessDayCalendar, description="Weekend definition plus holiday list")
    regulatory_reference: str = Field(
        default=("52 Pa. Code Ch. 56 (termination, medical protection), Ch. 14 "
                 "(winter moratorium, payment plans)"),
        description="Citation text carried onto notices and compliance findings")


class RateTier(BaseModel):
    """One inclining block of a tariff."""

    tier: int = Field(default=1, ge=1, description="Block number")
    from_units: int = Field(default=0, ge=0, description="Block start in billing units")
    to_units: Optional[int] = Field(default=None, description="Block end; null means infinity")
    rate_per_unit: float = Field(default=0.0, ge=0.0, description="Price per billing unit")


class RateSurcharge(BaseModel):
    """A surcharge applied on top of the rated commodity charge."""

    code: str = Field(default="", description="Surcharge code, e.g. STORMWATER")
    description: str = Field(default="", description="Customer-facing description")
    basis: Literal["PERCENT_OF_COMMODITY", "PER_ACCOUNT", "PER_UNIT"] = Field(
        default="PER_ACCOUNT", description="How the surcharge is computed")
    value: float = Field(default=0.0, ge=0.0, description="Rate, percent or per-account amount")


class SeasonalSurcharge(BaseModel):
    """A surcharge applied only inside a calendar window."""

    code: str = Field(default="", description="Surcharge code")
    description: str = Field(default="", description="Customer-facing description")
    start_md: str = Field(default="06-01", description="Window start (MM-DD)")
    end_md: str = Field(default="09-30", description="Window end (MM-DD)")
    basis: Literal["PERCENT_OF_COMMODITY", "PER_ACCOUNT", "PER_UNIT"] = Field(
        default="PER_ACCOUNT", description="How the surcharge is computed")
    value: float = Field(default=0.0, ge=0.0, description="Rate, percent or per-account amount")


class RateClassReference(BaseModel):
    """Tariff schedule: fixed charge, inclining-block commodity tiers and surcharges."""

    rate_class_id: str = Field(default="", description="Primary key, e.g. RC-RES1")
    name: str = Field(default="", description="Schedule name")
    customer_class: Literal[
        "RESIDENTIAL", "RESIDENTIAL_LOW_INCOME", "MULTI_FAMILY_MASTER", "COMMERCIAL",
        "INDUSTRIAL", "MUNICIPAL", "IRRIGATION", "CONSTRUCTION_TEMPORARY",
    ] = Field(default="RESIDENTIAL", description="Eligible account type")
    uom: Literal["CCF", "GAL", "KGAL", "MG"] = Field(default="CCF", description="Billing unit")
    effective_date: str = Field(default="2026-01-01", description="Tariff start date")
    expiration_date: Optional[str] = Field(default=None, description="Tariff end date; null means open")
    status: Literal["ACTIVE", "SUPERSEDED", "PENDING"] = Field(default="ACTIVE", description="Tariff status")
    fixed_charge: float = Field(default=0.0, ge=0.0, description="Monthly customer charge")
    tiers: List[RateTier] = Field(default_factory=list, description="Inclining-block commodity tiers")
    minimum_bill: float = Field(default=0.0, ge=0.0, description="Floor applied to the rated subtotal")
    fire_protection_charge: float = Field(default=0.0, ge=0.0, description="Private fire line charge")
    surcharges: List[RateSurcharge] = Field(default_factory=list, description="Unconditional surcharges")
    budget_billing_eligible: bool = Field(default=True, description="May enrol in levelized billing")
    deposit_multiplier_override: Optional[float] = Field(default=None, description="Overrides the profile deposit multiplier")
    seasonal_periods: List[SeasonalSurcharge] = Field(default_factory=list, description="Seasonal surcharge windows")


class Customer(BaseModel):
    """Billing party: may hold several accounts across premises."""

    customer_id: str = Field(default="", description="Primary key, C- plus 8 digits")
    customer_type: Literal[
        "RESIDENTIAL", "RESIDENTIAL_LOW_INCOME", "MULTI_FAMILY_MASTER", "COMMERCIAL",
        "INDUSTRIAL", "MUNICIPAL", "IRRIGATION", "CONSTRUCTION_TEMPORARY",
    ] = Field(default="RESIDENTIAL", description="Account type; drives deposit and protection rules")
    first_name: str = Field(default="", description="Given name")
    last_name: str = Field(default="", description="Family name")
    organization_name: Optional[str] = Field(default=None, description="Commercial/municipal name")
    display_name: str = Field(default="", description="Name used on bills and notices")
    email: Optional[str] = Field(default=None, description="e-Bill delivery address")
    phone_primary: Optional[str] = Field(default=None, description="Primary phone")
    mailing_address: PostalAddress = Field(default_factory=PostalAddress, description="Mailing address")
    language_preference: Literal["EN", "ES"] = Field(default="EN", description="Notice language")
    tax_id_masked: Optional[str] = Field(default=None, description="Masked tax identifier")
    liheap_enrolled: bool = Field(default=False, description="Low-income assistance enrolment")
    lifeline_protected: bool = Field(default=False, description="Protected class / third-party notification flag")
    third_party_notify: Optional[ThirdPartyNotify] = Field(default=None, description="Third-party notice recipient")
    paperless: bool = Field(default=False, description="Suppress printed bill")
    status: Literal["ACTIVE", "INACTIVE"] = Field(default="ACTIVE", description="Customer status")
    created_at: str = Field(default="2026-01-01T00:00:00Z", description="ISO 8601 UTC creation timestamp")


class ServiceAddress(BaseModel):
    """Premise / service point: the shared key with the field-services department."""

    premise_id: str = Field(default="", description="Primary key, 10 digits")
    address_line1: str = Field(default="", description="Street address line 1")
    address_line2: Optional[str] = Field(default=None, description="Street address line 2")
    city: str = Field(default="Millbrook", description="City")
    state: str = Field(default="PA", description="State code")
    postal_code: str = Field(default="17041", description="Postal code")
    service_area: str = Field(default="DIST_2", description="Pressure zone / district")
    route_code: str = Field(default="", description="Meter-reading route, e.g. R-07A")
    billing_cycle: int = Field(default=1, ge=1, le=21, description="Read/bill cycle 1-21")
    premise_type: Literal[
        "SINGLE_FAMILY", "MULTI_FAMILY", "COMMERCIAL", "INDUSTRIAL", "MUNICIPAL",
        "IRRIGATION", "FIRE_LINE", "VACANT_LOT",
    ] = Field(default="SINGLE_FAMILY", description="Premise type")
    unit_number: Optional[str] = Field(default=None, description="Unit for multi-family premises")
    owner_customer_id: str = Field(default="", description="Property owner customer id")
    occupancy: Literal["OWNER_OCCUPIED", "TENANT", "VACANT"] = Field(default="OWNER_OCCUPIED", description="Occupancy")
    service_status: Literal["ACTIVE", "SUSPENDED", "INACTIVE", "VACANT"] = Field(
        default="ACTIVE", description="Water service state")
    fire_service_flag: bool = Field(default=False, description="Private fire line")
    irrigation_only_flag: bool = Field(default=False, description="Seasonal / irrigation service")
    critical_customer_flag: bool = Field(default=False, description="Hospital/school/nursing home")
    meter_id: str = Field(default="", description="Currently installed meter")
    latitude: float = Field(default=41.2407, description="Latitude")
    longitude: float = Field(default=-76.9271, description="Longitude")


class Meter(BaseModel):
    """Read-only projection of the field-services meter inventory."""

    meter_id: str = Field(default="", description="Primary key, M- plus 7 digits")
    meter_number: str = Field(default="", description="Number printed on the meter body")
    premise_id: str = Field(default="", description="Premise where installed")
    size_inches: float = Field(default=0.625, ge=0.0, description="Service size")
    meter_type: Literal["POSITIVE_DISPLACEMENT", "COMPOUND", "TURBINE", "ULTRASONIC"] = Field(
        default="POSITIVE_DISPLACEMENT", description="Meter technology")
    uom: Literal["CCF", "GAL", "KGAL", "MG"] = Field(default="CCF", description="Register unit")
    multiplier: int = Field(default=1, ge=1, description="Register multiplier applied to the read")
    install_date: str = Field(default="2020-01-01", description="Installation date")
    last_test_date: str = Field(default="2024-01-01", description="Last accuracy test date")
    amr_enabled: bool = Field(default=True, description="AMI/AMR meter")
    status: Literal["IN_SERVICE", "OUT_OF_SERVICE", "FAULTY", "REMOVED"] = Field(
        default="IN_SERVICE", description="Meter status")
    owner_department: str = Field(default="MeterFieldServiceDesk", description="Provenance marker")


class AutopaySettings(BaseModel):
    """Autopay preferences on an account."""

    enabled: bool = Field(default=False, description="Autopay switched on")
    method: Optional[str] = Field(default=None, description="Payment method used by autopay")
    masked_account: Optional[str] = Field(default=None, description="Masked funding account")
    day: Optional[int] = Field(default=None, ge=1, le=28, description="Day of month autopay runs")


class BudgetBilling(BaseModel):
    """Levelized billing enrolment."""

    enrolled: bool = Field(default=False, description="Enrolled in budget billing")
    levelized_amount: Optional[float] = Field(default=None, description="Levelized monthly amount")
    enrolled_date: Optional[str] = Field(default=None, description="Enrolment date")
    trueup_month: Optional[int] = Field(default=None, ge=1, le=12, description="Month the true-up settles")


class Account(BaseModel):
    """The core billing agreement at a premise."""

    account_id: str = Field(default="", description="Primary key, 10 digits")
    customer_id: str = Field(default="", description="Billing party")
    premise_id: str = Field(default="", description="Service location")
    rate_class_id: str = Field(default="", description="Assigned tariff")
    account_type: Literal[
        "RESIDENTIAL", "RESIDENTIAL_LOW_INCOME", "MULTI_FAMILY_MASTER", "COMMERCIAL",
        "INDUSTRIAL", "MUNICIPAL", "IRRIGATION", "CONSTRUCTION_TEMPORARY",
    ] = Field(default="RESIDENTIAL", description="Account type")
    service_status: Literal["PENDING", "ACTIVE", "SUSPENDED", "CLOSED"] = Field(
        default="PENDING", description="Account lifecycle state")
    landlord_agreement: bool = Field(default=False, description="Owner liable for tenant usage")
    start_date: str = Field(default="2026-01-01", description="Service start date")
    stop_date: Optional[str] = Field(default=None, description="Service end date")
    billing_cycle: int = Field(default=1, ge=1, le=21, description="Read/bill cycle")
    deposit_required: bool = Field(default=False, description="Deposit assessed at opening")
    deposit_held: float = Field(default=0.0, ge=0.0, description="Deposit currently on hand")
    deposit_interest_accrued: float = Field(default=0.0, ge=0.0, description="Interest accrued on the deposit")
    autopay: AutopaySettings = Field(default_factory=AutopaySettings, description="Autopay preferences")
    budget_billing: BudgetBilling = Field(default_factory=BudgetBilling, description="Budget billing enrolment")
    paperless: bool = Field(default=False, description="Suppress printed bill")
    tax_exempt: bool = Field(default=False, description="Municipal tax exemption")
    mailing_address: Optional[PostalAddress] = Field(default=None, description="Bill mailing override")
    notes: Optional[str] = Field(default=None, description="Operator notes")
    last_bill_id: Optional[str] = Field(default=None, description="Most recent bill")
    last_bill_date: Optional[str] = Field(default=None, description="Date of the most recent bill")
    next_read_date: Optional[str] = Field(default=None, description="Next scheduled read date")
    refund_due_date: Optional[str] = Field(default=None, description="Deadline to refund a credit balance after close")
    delinquency_stage: Literal[
        "CURRENT", "PAST_DUE", "PENALTY_ASSESSED", "NOTICE_READY", "NOTICE_ISSUED",
        "SUSPENDED", "RESTORED",
    ] = Field(default="CURRENT", description="Delinquency ladder stage")
    open_notice_id: Optional[str] = Field(default=None, description="Active shutoff notice")
    active_hold_ids: List[str] = Field(default_factory=list, description="Active hardship holds")
    active_plan_id: Optional[str] = Field(default=None, description="Active payment plan")
    created_at: str = Field(default="2026-01-01T00:00:00Z", description="ISO 8601 UTC creation timestamp")
    updated_at: str = Field(default="2026-01-01T00:00:00Z", description="ISO 8601 UTC last-update timestamp")


class ReadValidation(BaseModel):
    """Validation flags captured when a read is accepted."""

    high_read: bool = Field(default=False, description="Usage above the review threshold")
    low_read: bool = Field(default=False, description="Usage well below the trailing average")
    zero_use: bool = Field(default=False, description="No usage in the period")
    rollover: bool = Field(default=False, description="Register rollover detected")
    messages: List[str] = Field(default_factory=list, description="Validation notes")


class MeterRead(BaseModel):
    """A validated meter read; the commodity quantity billing consumes."""

    read_id: str = Field(default="", description="Primary key, RD- plus 10 digits")
    meter_id: str = Field(default="", description="Read meter")
    premise_id: str = Field(default="", description="Premise served")
    account_id: str = Field(default="", description="Account billed")
    read_date: str = Field(default="2026-01-01", description="Date of the read")
    read_source: Literal["AMI", "AMR_DRIVE_BY", "FIELD", "CUSTOMER", "ESTIMATE", "OFF_CYCLE"] = Field(
        default="FIELD", description="How the read was obtained")
    read_type: Literal["ACTUAL", "ESTIMATED", "CUSTOMER", "FINAL", "OFF_CYCLE", "ADJUSTED"] = Field(
        default="ACTUAL", description="Read type")
    prior_reading: int = Field(default=0, ge=0, description="Previous register value")
    current_reading: int = Field(default=0, ge=0, description="New register value")
    usage: int = Field(default=0, ge=0, description="(current - prior) x multiplier")
    uom: Literal["CCF", "GAL", "KGAL", "MG"] = Field(default="CCF", description="Register unit")
    multiplier: int = Field(default=1, ge=1, description="Meter multiplier copied at entry")
    validation: ReadValidation = Field(default_factory=ReadValidation, description="Validation flags")
    status: Literal["VALIDATED", "PENDING_REVIEW", "BILLED", "VOID", "REJECTED"] = Field(
        default="VALIDATED", description="Read status")
    service_order_id: Optional[str] = Field(default=None, description="Field order that produced the read")
    estimated_of_read_id: Optional[str] = Field(default=None, description="Read this estimate replaces")
    created_at: str = Field(default="2026-01-01T00:00:00Z", description="ISO 8601 UTC creation timestamp")


class ChargeLine(BaseModel):
    """One line of a bill."""

    line_number: int = Field(default=1, ge=1, description="Line number")
    charge_code: str = Field(default="", description="Charge code, e.g. SVC_CHARGE")
    description: str = Field(default="", description="Customer-facing description")
    quantity: float = Field(default=0.0, description="Billed quantity")
    unit: str = Field(default="", description="Unit of the quantity")
    rate: float = Field(default=0.0, description="Rate applied")
    amount: float = Field(default=0.0, description="Extended amount")


class BillRead(BaseModel):
    """The read (or estimate) a bill was rated from."""

    read_id: Optional[str] = Field(default=None, description="Read identifier")
    read_date: Optional[str] = Field(default=None, description="Read date")
    read_type: str = Field(default="ACTUAL", description="Read type")
    read_source: str = Field(default="FIELD", description="Read source")
    prior_reading: int = Field(default=0, ge=0, description="Previous register value")
    current_reading: int = Field(default=0, ge=0, description="Register value read")
    usage: int = Field(default=0, ge=0, description="Billed usage")
    uom: str = Field(default="CCF", description="Unit of the billed usage")
    estimated: bool = Field(default=False, description="Rated from an estimate")


class Bill(BaseModel):
    """The rated demand for payment for a service period."""

    bill_id: str = Field(default="", description="Primary key, BL- plus 10 digits")
    account_id: str = Field(default="", description="Billed account")
    bill_type: Literal[
        "REGULAR", "FINAL", "OFF_CYCLE", "REBILL", "PENALTY", "BUDGET_TRUEUP",
    ] = Field(default="REGULAR", description="Bill type")
    status: Literal["DRAFT", "FINAL", "VOID", "REBILLED"] = Field(default="DRAFT", description="Bill status")
    bill_date: str = Field(default="2026-01-01", description="Bill date")
    due_date: str = Field(default="2026-01-22", description="Payment due date")
    period_start: str = Field(default="2026-01-01", description="Service period start")
    period_end: str = Field(default="2026-01-01", description="Service period end")
    days: int = Field(default=1, ge=0, description="Service days in the period")
    read: BillRead = Field(default_factory=BillRead, description="Read the bill was rated from")
    rate_class_id: str = Field(default="", description="Tariff applied")
    charge_lines: List[ChargeLine] = Field(default_factory=list, description="Rated charge lines")
    usage_total: int = Field(default=0, ge=0, description="Total billed quantity")
    usage_uom: str = Field(default="CCF", description="Unit of the billed quantity")
    subtotal: float = Field(default=0.0, description="Sum of charge lines after the minimum bill floor")
    minimum_bill_applied: bool = Field(default=False, description="Minimum bill lifted the subtotal")
    previous_balance: float = Field(default=0.0, description="Arrears carried onto the bill")
    payments_applied: float = Field(default=0.0, ge=0.0, description="Credits applied at generation")
    late_fee: float = Field(default=0.0, ge=0.0, description="Penalty included on the bill")
    adjustments: float = Field(default=0.0, description="Signed adjustment net on the bill")
    total_due: float = Field(default=0.0, description="subtotal + previous_balance - payments_applied + late_fee + adjustments")
    amount_due_now: float = Field(default=0.0, description="Arrears-excluded current amount")
    currency: str = Field(default="USD", description="Currency code")
    ledger_transaction_id: Optional[str] = Field(default=None, description="Ledger transaction posted for the bill")
    void_reason_code: Optional[str] = Field(default=None, description="Reason code recorded on void")
    void_note: Optional[str] = Field(default=None, description="Free text recorded on void")
    rebill_of_bill_id: Optional[str] = Field(default=None, description="Voided bill this corrects")
    rendered_date: Optional[str] = Field(default=None, description="Print / e-delivery date")
    created_at: str = Field(default="2026-01-01T00:00:00Z", description="ISO 8601 UTC creation timestamp")


class TransactionReference(BaseModel):
    """Links from a ledger entry back to the business document that caused it."""

    bill_id: Optional[str] = Field(default=None, description="Related bill")
    payment_id: Optional[str] = Field(default=None, description="Related payment")
    adjustment_id: Optional[str] = Field(default=None, description="Related adjustment")
    plan_id: Optional[str] = Field(default=None, description="Related payment plan")
    notice_id: Optional[str] = Field(default=None, description="Related shutoff notice")
    service_order_id: Optional[str] = Field(default=None, description="Related service order")


class FinancialTransaction(BaseModel):
    """The single audit ledger: every money movement posts here."""

    transaction_id: str = Field(default="", description="Primary key, FT- plus 8 digits")
    account_id: str = Field(default="", description="Account the entry belongs to")
    ft_type: Literal[
        "BILL", "PAYMENT", "ADJUSTMENT", "LATE_FEE", "DEPOSIT", "DEPOSIT_INTEREST",
        "DEPOSIT_APPLIED", "RETURNED_PAYMENT", "NSF_FEE", "RECONNECT_FEE", "METER_TEST_FEE",
        "METER_SWAP_FEE", "REFUND", "BUDGET_TRUEUP", "WRITE_OFF",
    ] = Field(default="BILL", description="Transaction type")
    amount: float = Field(default=0.0, description="Signed amount; positive is a charge")
    currency: str = Field(default="USD", description="Currency code")
    posting_date: str = Field(default="2026-01-01", description="GL posting date")
    effective_date: str = Field(default="2026-01-01", description="Effective date of the movement")
    due_date: Optional[str] = Field(default=None, description="Due date for bills and penalties")
    status: Literal["POSTED", "REVERSED", "PENDING"] = Field(default="POSTED", description="Entry status")
    open_amount: float = Field(default=0.0, description="Unpaid / unapplied remainder")
    aging_bucket: Literal[
        "CREDIT", "CURRENT", "DAYS_1_30", "DAYS_31_60", "DAYS_61_90", "DAYS_OVER_90",
    ] = Field(default="CURRENT", description="Aging bucket recomputed at read time")
    reference: TransactionReference = Field(default_factory=TransactionReference, description="Source document links")
    description: str = Field(default="", description="Customer-facing text")
    reversed_by_transaction_id: Optional[str] = Field(default=None, description="Reversing entry")
    created_by: str = Field(default="desk_operator", description="Posting operator")


class PaymentApplication(BaseModel):
    """One allocation of a payment against an open charge."""

    bill_id: str = Field(default="", description="Bill paid")
    transaction_id: str = Field(default="", description="Charge transaction settled")
    amount_applied: float = Field(default=0.0, ge=0.0, description="Amount allocated")


class Payment(BaseModel):
    """Tendered funds and their allocation across open charges."""

    payment_id: str = Field(default="", description="Primary key, PMT- plus 10 digits")
    account_id: str = Field(default="", description="Credited account")
    amount: float = Field(default=0.0, gt=0.0, description="Tendered amount")
    payment_date: str = Field(default="2026-01-01", description="Tender date")
    posted_date: str = Field(default="2026-01-01", description="Posting date")
    method: Literal[
        "ACH", "CREDIT_CARD", "DEBIT_CARD", "CASH", "CHECK", "MONEY_ORDER",
        "CASHIER_CHECK", "RETURNED_CHECK_REPLACEMENT", "THIRD_PARTY_ASSISTANCE",
    ] = Field(default="ACH", description="Payment method")
    channel: Literal["COUNTER", "MAIL", "ONLINE", "IVR", "KIOSK", "AUTOPAY", "LOCKBOX"] = Field(
        default="COUNTER", description="Payment channel")
    check_number: Optional[str] = Field(default=None, description="Check number")
    masked_account: Optional[str] = Field(default=None, description="Masked funding account")
    confirmation_number: str = Field(default="", description="Generated confirmation number")
    status: Literal["SETTLED", "PENDING", "RETURNED", "REVERSED"] = Field(default="SETTLED", description="Payment status")
    applications: List[PaymentApplication] = Field(default_factory=list, description="Allocations")
    unapplied_amount: float = Field(default=0.0, ge=0.0, description="Credit left on the account")
    cancelled_notice_id: Optional[str] = Field(default=None, description="Shutoff notice this payment cancelled")
    return_code: Optional[str] = Field(default=None, description="Bank return code, e.g. R01")
    return_reason: Optional[str] = Field(default=None, description="Human-readable return reason")
    reversed_by_payment_id: Optional[str] = Field(default=None, description="Reversing payment")
    created_at: str = Field(default="2026-01-01T00:00:00Z", description="ISO 8601 UTC creation timestamp")


class Adjustment(BaseModel):
    """A controlled credit or debit against an account."""

    adjustment_id: str = Field(default="", description="Primary key, ADJ- plus 7 digits")
    account_id: str = Field(default="", description="Adjusted account")
    adjustment_type: Literal["CREDIT", "DEBIT"] = Field(default="CREDIT", description="Credit or debit")
    amount: float = Field(default=0.0, gt=0.0, description="Positive magnitude")
    reason_code: Literal[
        "LEAK_ADJUSTMENT", "HIGH_BILL_REVIEW", "METER_ERROR", "BILLING_ERROR",
        "ESTIMATE_TRUED_UP", "TIME_OF_SERVICE_ERROR", "WRONG_RATE_CLASS", "GOODWILL_CREDIT",
        "LOW_INCOME_ASSISTANCE", "LIHWAP_BENEFIT", "DEPOSIT_APPLIED", "DEPOSIT_INTEREST",
        "DEPOSIT_REFUND", "NSF_REVERSAL", "COURTESY_CREDIT", "REBATE", "PENALTY_REVERSAL",
        "BANKRUPTCY_WRITE_OFF",
    ] = Field(default="GOODWILL_CREDIT", description="Controlled adjustment reason")
    reason_note: Optional[str] = Field(default=None, description="Free text shown on the ledger")
    effective_date: str = Field(default="2026-01-01", description="Effective date")
    related_bill_id: Optional[str] = Field(default=None, description="Bill the adjustment relates to")
    related_service_order_id: Optional[str] = Field(default=None, description="Field order evidencing a metering error")
    approver_code: Optional[str] = Field(default=None, description="Supervisor code above the auto-approval limit")
    status: Literal["POSTED", "PENDING_APPROVAL", "DENIED", "REVERSED"] = Field(default="POSTED", description="Adjustment status")
    ledger_transaction_id: Optional[str] = Field(default=None, description="Ledger entry posted")
    created_at: str = Field(default="2026-01-01T00:00:00Z", description="ISO 8601 UTC creation timestamp")


class ProtectionCheck(BaseModel):
    """Result of the protection gate run at notice issuance."""

    checked_at: str = Field(default="", description="ISO 8601 UTC check timestamp")
    protected: bool = Field(default=False, description="Whether a protection applied")
    reasons: List[str] = Field(default_factory=list, description="Protective reasons found")


class ShutoffNotice(BaseModel):
    """The regulated written termination notice."""

    notice_id: str = Field(default="", description="Primary key, NTC-YYYY- plus 6 digits")
    account_id: str = Field(default="", description="Noticed account")
    notice_type: Literal[
        "COURTESY_REMINDER", "DELINQUENCY", "TEN_DAY", "FINAL_NOTICE", "DOOR_POSTING",
        "FIELD_DISCONNECT_REQUEST", "RESTORATION_NOTICE",
    ] = Field(default="TEN_DAY", description="Notice type")
    issue_date: str = Field(default="2026-01-01", description="Issue date")
    delivery_method: Literal["FIRST_CLASS_MAIL", "CERTIFIED_MAIL", "PERSONAL_SERVICE", "POSTED"] = Field(
        default="FIRST_CLASS_MAIL", description="Delivery method")
    served_date: Optional[str] = Field(default=None, description="Actual delivery date")
    amount_due_at_issue: float = Field(default=0.0, ge=0.0, description="Arrearage at issue")
    cutoff_date: str = Field(default="2026-01-11", description="Earliest lawful termination date")
    hearing_rights_deadline: Optional[str] = Field(default=None, description="Deadline to contest the notice")
    status: Literal[
        "ISSUED", "SERVED", "PAID_IN_FULL", "CANCELLED", "SUPPRESSED", "SHUT_OFF", "VOID",
    ] = Field(default="ISSUED", description="Notice status")
    protection_check: ProtectionCheck = Field(default_factory=ProtectionCheck, description="Protection gate result")
    service_order_id: Optional[str] = Field(default=None, description="Field order executing the shutoff")
    cancellation_reason: Optional[str] = Field(default=None, description="Reason recorded on cancellation")
    override_reason: Optional[str] = Field(default=None, description="Operator justification recorded on the notice")
    regulatory_citation: str = Field(default="52 Pa. Code § 56.11", description="Citation from the profile")


class CertifyingProvider(BaseModel):
    """Medical certification provider details."""

    name: str = Field(default="", description="Provider name")
    license_number: Optional[str] = Field(default=None, description="State licence number")
    npi: Optional[str] = Field(default=None, description="National Provider Identifier")
    phone: Optional[str] = Field(default=None, description="Provider phone")


class HardshipHold(BaseModel):
    """A medical, hardship, low-income, bankruptcy, dispute or moratorium protection."""

    hold_id: str = Field(default="", description="Primary key, HLD- plus 6 digits")
    account_id: str = Field(default="", description="Protected account")
    hold_type: Literal[
        "MEDICAL_CERTIFICATION", "HARDSHIP", "LIHEAP_ENROLLED", "LIHWAP_ENROLLED",
        "BANKRUPTCY", "DISPUTE", "WEATHER_MORATORIUM", "ACTIVE_DUTY",
    ] = Field(default="HARDSHIP", description="Protection type")
    reason: str = Field(default="", description="Required reason")
    certifying_provider: Optional[CertifyingProvider] = Field(default=None, description="Medical provider details")
    certification_date: Optional[str] = Field(default=None, description="Certification date")
    start_date: str = Field(default="2026-01-01", description="Protection start")
    expiry_date: str = Field(default="2026-01-31", description="Protection end")
    cumulative_days_used: int = Field(default=0, ge=0, description="Cumulative protected days across renewals")
    documentation_ref: Optional[str] = Field(default=None, description="Scanned certification reference")
    status: Literal["ACTIVE", "EXPIRED", "RELEASED"] = Field(default="ACTIVE", description="Hold status")
    release_reason: Optional[str] = Field(default=None, description="Reason the hold ended")
    related_notice_id: Optional[str] = Field(default=None, description="Notice suppressed by this hold")


class Installment(BaseModel):
    """One scheduled installment of a payment plan."""

    number: int = Field(default=1, ge=1, description="Installment number")
    due_date: str = Field(default="2026-01-01", description="Due date")
    amount: float = Field(default=0.0, ge=0.0, description="Amount due")
    status: Literal["PENDING", "PAID", "MISSED"] = Field(default="PENDING", description="Installment status")
    paid_date: Optional[str] = Field(default=None, description="Date paid")
    payment_id: Optional[str] = Field(default=None, description="Payment that settled it")


class PaymentPlan(BaseModel):
    """An amortisation agreement over arrears, or a levelized budget arrangement."""

    plan_id: str = Field(default="", description="Primary key, PLAN- plus 6 digits")
    account_id: str = Field(default="", description="Enrolled account")
    plan_type: Literal["INSTALLMENT_ARREARS", "DEFERRED_PAYMENT", "BUDGET_BILLING", "MEDICAL_PLAN"] = Field(
        default="INSTALLMENT_ARREARS", description="Plan type")
    status: Literal["ACTIVE", "COMPLETED", "DEFAULTED", "CANCELLED"] = Field(default="ACTIVE", description="Plan status")
    arrearage_amount: float = Field(default=0.0, gt=0.0, description="Debt being amortised")
    down_payment: float = Field(default=0.0, ge=0.0, description="Down payment collected")
    down_payment_paid_date: Optional[str] = Field(default=None, description="Date the down payment was paid")
    installment_amount: float = Field(default=0.0, ge=0.0, description="Per-installment amount")
    installment_count: int = Field(default=1, ge=1, description="Term in installments")
    installments_paid: int = Field(default=0, ge=0, description="Installments settled to date")
    frequency: Literal["MONTHLY", "SEMI_MONTHLY", "WEEKLY"] = Field(default="MONTHLY", description="Payment frequency")
    first_due_date: str = Field(default="2026-01-01", description="Date of installment 1")
    next_due_date: Optional[str] = Field(default=None, description="Date of the next unpaid installment")
    missed_installments: int = Field(default=0, ge=0, description="Consecutive missed installments")
    default_date: Optional[str] = Field(default=None, description="Date the plan defaulted")
    installment_schedule: List[Installment] = Field(default_factory=list, description="Generated schedule")
    notes: Optional[str] = Field(default=None, description="Operator notes")
    created_at: str = Field(default="2026-01-01T00:00:00Z", description="ISO 8601 UTC creation timestamp")


class BillableCharge(BaseModel):
    """A field-services charge posted back to billing."""

    charge_code: str = Field(default="", description="Charge code")
    description: str = Field(default="", description="Description")
    amount: float = Field(default=0.0, ge=0.0, description="Amount in USD")


class ServiceOrderRequest(BaseModel):
    """The outbound work request to the field-services department."""

    service_order_id: str = Field(default="", description="Primary key, SO- plus 6 digits")
    account_id: str = Field(default="", description="Requesting account")
    premise_id: str = Field(default="", description="Premise the work is at")
    meter_id: str = Field(default="", description="Meter involved")
    order_type: Literal[
        "FINAL_READ", "METER_REREAD", "METER_TEST", "METER_SWAP", "METER_SET", "METER_PULL",
        "LEAK_INVESTIGATION", "SHUT_OFF", "RESTORE_SERVICE", "AMR_REPAIR", "PRESSURE_CHECK",
        "CROSS_CONNECTION_CHECK",
    ] = Field(default="FINAL_READ", description="Requested work")
    priority: Literal["ROUTINE", "URGENT", "EMERGENCY"] = Field(default="ROUTINE", description="Priority")
    reason: str = Field(default="", description="Reason for the order")
    related_notice_id: Optional[str] = Field(default=None, description="Notice the order executes")
    related_bill_id: Optional[str] = Field(default=None, description="Bill the order relates to")
    requested_date: str = Field(default="2026-01-01", description="Requested date")
    scheduled_date: Optional[str] = Field(default=None, description="Scheduled appointment date")
    status: Literal["REQUESTED", "SCHEDULED", "IN_PROGRESS", "COMPLETED", "CANCELLED"] = Field(
        default="REQUESTED", description="Order status")
    crew_id: Optional[str] = Field(default=None, description="Assigned crew")
    completion_date: Optional[str] = Field(default=None, description="Date completed")
    result_code: Optional[str] = Field(default=None, description="Field result code")
    completion_notes: Optional[str] = Field(default=None, description="Field notes")
    resulting_read_id: Optional[str] = Field(default=None, description="Read created by the order")
    resulting_meter_id: Optional[str] = Field(default=None, description="New meter installed on a swap")
    notes: Optional[str] = Field(default=None, description="Operator notes")
    billable_charges: List[BillableCharge] = Field(default_factory=list, description="Charges posted to the next bill")


# --------------------------------------------------------------------------------------
# Seed builders (reference data plus a small realistic fixture)
# --------------------------------------------------------------------------------------

def _seed_rate_classes() -> Dict[str, RateClassReference]:
    def rc(rid, name, cls, fixed, tiers, minimum, surcharges=(), seasonal=(), fire=0.0, uom="CCF"):
        return RateClassReference(
            rate_class_id=rid,
            name=name,
            customer_class=cls,
            uom=uom,
            effective_date="2026-01-01",
            expiration_date=None,
            status="ACTIVE",
            fixed_charge=fixed,
            tiers=[RateTier(tier=i + 1, from_units=f, to_units=t, rate_per_unit=r)
                   for i, (f, t, r) in enumerate(tiers)],
            minimum_bill=minimum,
            fire_protection_charge=fire,
            surcharges=[RateSurcharge(code=c, description=d, basis=b, value=v) for (c, d, b, v) in surcharges],
            budget_billing_eligible=True,
            deposit_multiplier_override=None,
            seasonal_periods=[SeasonalSurcharge(code=c, description=d, start_md=s, end_md=e, basis=b, value=v)
                              for (c, d, s, e, b, v) in seasonal],
        )

    rows = [
        rc("RC-RES1", "RES-1 Residential General Service", "RESIDENTIAL", 14.75,
           [(0, 6, 3.42), (6, 26, 4.11), (26, None, 5.06)], 18.00,
           [("STORMWATER", "Storm water management fee", "PER_ACCOUNT", 8.50),
            ("STATE_ASSESSMENT", "State regulatory assessment", "PERCENT_OF_COMMODITY", 0.025)]),
        rc("RC-RES2", "RES-2 Low-Income Assist", "RESIDENTIAL_LOW_INCOME", 9.50,
           [(0, 6, 2.55), (6, 20, 3.30), (20, None, 4.75)], 18.00,
           [("STORMWATER", "Storm water management fee", "PER_ACCOUNT", 8.50)]),
        rc("RC-RES3", "RES-3 Multi-Family Master Metered", "MULTI_FAMILY_MASTER", 22.00,
           [(0, 30, 3.05), (30, None, 3.85)], 25.00,
           [("STORMWATER", "Storm water management fee", "PER_UNIT", 4.25)]),
        rc("RC-RES4", "RES-4 Residential Seasonal Irrigation Only", "IRRIGATION", 18.00,
           [(0, 10, 3.90), (10, None, 4.85)], 20.00, (),
           [("IRRIGATION_SEASONAL", "Seasonal irrigation surcharge", "06-01", "09-30", "PER_ACCOUNT", 6.00)]),
        rc("RC-COM1", "COM-1 Commercial Small", "COMMERCIAL", 24.50,
           [(0, 10, 3.65), (10, None, 4.45)], 30.00,
           [("STORMWATER", "Storm water management fee", "PER_ACCOUNT", 12.00)]),
        rc("RC-COM2", "COM-2 Commercial Large", "COMMERCIAL", 68.00,
           [(0, 40, 3.20), (40, None, 4.05)], 85.00,
           [("DEMAND_CHARGE", "Demand / size charge", "PER_ACCOUNT", 18.00)]),
        rc("RC-IND1", "IND-1 Industrial", "INDUSTRIAL", 145.00,
           [(0, 100, 2.95), (100, None, 3.60)], 160.00,
           [("STATE_ASSESSMENT", "State regulatory assessment", "PERCENT_OF_COMMODITY", 0.025)]),
        rc("RC-MUN1", "MUN-1 Municipal / Public Authority", "MUNICIPAL", 32.00,
           [(0, 50, 2.80), (50, None, 3.35)], 40.00),
        rc("RC-CON1", "CON-1 Construction / Temporary", "CONSTRUCTION_TEMPORARY", 45.00,
           [(0, 15, 5.25), (15, None, 6.10)], 55.00),
        rc("RC-FIR1", "FIR-1 Private Fire Protection", "COMMERCIAL", 12.00,
           [(0, 0, 0.0)], 12.00, ()),
        rc("RC-WHL1", "WHL-1 Wholesale Resale", "COMMERCIAL", 210.00,
           [(0, 250, 2.40), (250, None, 2.90)], 240.00),
        rc("RC-IRR1", "IRR-1 Irrigation (metered, seasonal)", "IRRIGATION", 26.00,
           [(0, 25, 3.45), (25, None, 4.30)], 32.00, (),
           [("IRRIGATION_SEASONAL", "Seasonal irrigation surcharge", "06-01", "09-30", "PER_ACCOUNT", 8.00)]),
    ]
    return {row.rate_class_id: row for row in rows}


def _seed_customers() -> Dict[str, Customer]:
    def cust(cid, ctype, first, last, org, line1, zipc, liheap=False, lifeline=False, phone=None, email=None):
        return Customer(
            customer_id=cid, customer_type=ctype, first_name=first, last_name=last,
            organization_name=org, display_name=(org if org else f"{first} {last}"),
            email=email, phone_primary=phone,
            mailing_address=PostalAddress(line1=line1, line2=None, city="Millbrook", state="PA", postal_code=zipc),
            language_preference="EN", tax_id_masked=None, liheap_enrolled=liheap,
            lifeline_protected=lifeline, third_party_notify=None, paperless=False,
            status="ACTIVE", created_at="2019-06-14T09:00:00Z",
        )

    rows = [
        cust("C-10048217", "RESIDENTIAL", "Dana", "Whitfield", None, "418 Ashbury Lane", "17041",
             phone="(570) 555-0134", email="dana.whitfield@example.com"),
        cust("C-10071990", "RESIDENTIAL", "Marcus", "Delgado", None, "129 Corbin Street", "17041",
             phone="(570) 555-0187"),
        cust("C-10077341", "MUNICIPAL", "Ellen", "Pruitt", "Millbrook Borough Authority",
             "1 Municipal Plaza", "17041", phone="(570) 555-0100"),
        cust("C-10081563", "RESIDENTIAL_LOW_INCOME", "Elena", "Ruiz", None, "77 Willow Court", "17041",
             liheap=True, phone="(570) 555-0166"),
        cust("C-10090022", "RESIDENTIAL", "Priya", "Raman", None, "902 Ridge Road", "17041",
             phone="(570) 555-0193"),
    ]
    return {row.customer_id: row for row in rows}


def _seed_premises() -> Dict[str, ServiceAddress]:
    def prem(pid, line1, route, cycle, ptype, owner, occupancy, meter, critical=False, status="ACTIVE"):
        return ServiceAddress(
            premise_id=pid, address_line1=line1, address_line2=None, city="Millbrook", state="PA",
            postal_code="17041", service_area="DIST_2", route_code=route, billing_cycle=cycle,
            premise_type=ptype, unit_number=None, owner_customer_id=owner, occupancy=occupancy,
            service_status=status, fire_service_flag=False, irrigation_only_flag=False,
            critical_customer_flag=critical, meter_id=meter,
        )

    rows = [
        prem("5312004127", "418 Ashbury Lane", "R-07A", 7, "SINGLE_FAMILY", "C-10048217", "OWNER_OCCUPIED", "M-4471902"),
        prem("5312007781", "129 Corbin Street", "R-07A", 7, "SINGLE_FAMILY", "C-10071990", "OWNER_OCCUPIED", "M-4472210"),
        prem("5312009330", "77 Willow Court", "R-07B", 7, "SINGLE_FAMILY", "C-10081563", "OWNER_OCCUPIED", "M-4472801"),
        prem("5312010001", "1 Municipal Plaza", "R-12A", 12, "MUNICIPAL", "C-10077341", "OWNER_OCCUPIED", "M-4473500", True),
        prem("5312005540", "902 Ridge Road", "R-07A", 7, "SINGLE_FAMILY", "C-10090022", "VACANT", "M-4474100"),
        prem("5312006651", "55 Quarry Road", "R-12A", 12, "COMMERCIAL", "C-10090022", "VACANT", "M-4474200"),
    ]
    return {row.premise_id: row for row in rows}


def _seed_meters() -> Dict[str, Meter]:
    def met(mid, premise, size, mtype, install, tested, status="IN_SERVICE", number=None):
        return Meter(
            meter_id=mid, meter_number=number or mid[2:], premise_id=premise, size_inches=size,
            meter_type=mtype, uom="CCF", multiplier=1, install_date=install, last_test_date=tested,
            amr_enabled=True, status=status, owner_department="MeterFieldServiceDesk",
        )

    rows = [
        met("M-4471902", "5312004127", 0.625, "POSITIVE_DISPLACEMENT", "2019-06-14", "2024-05-02"),
        met("M-4472210", "5312007781", 1.0, "POSITIVE_DISPLACEMENT", "2015-03-11", "2023-08-19"),
        met("M-4472801", "5312009330", 0.625, "ULTRASONIC", "2021-09-01", "2025-01-14"),
        met("M-4473500", "5312010001", 2.0, "COMPOUND", "2012-07-30", "2024-11-03"),
        met("M-4474100", "5312005540", 1.0, "POSITIVE_DISPLACEMENT", "2026-01-05", "2026-01-05"),
        met("M-4474200", "5312006651", 1.0, "POSITIVE_DISPLACEMENT", "2026-01-05", "2026-01-05"),
        met("M-4475500", "", 1.0, "POSITIVE_DISPLACEMENT", "2020-04-01", "2024-04-01"),
    ]
    return {row.meter_id: row for row in rows}


def _seed_accounts() -> Dict[str, Account]:
    def acct(aid, cid, pid, rc, atype, cycle, stage, start, deposit=0.0, bill=None, bill_date=None,
             tax_exempt=False, refund_due=None):
        return Account(
            account_id=aid, customer_id=cid, premise_id=pid, rate_class_id=rc, account_type=atype,
            service_status="ACTIVE", landlord_agreement=False, start_date=start, stop_date=None,
            billing_cycle=cycle, deposit_required=deposit > 0, deposit_held=deposit,
            deposit_interest_accrued=0.0, paperless=False, tax_exempt=tax_exempt,
            last_bill_id=bill, last_bill_date=bill_date, next_read_date=None, refund_due_date=refund_due,
            delinquency_stage=stage, created_at=f"{start}T08:00:00Z", updated_at="2026-02-21T08:00:00Z",
        )

    rows = [
        acct("1000248730", "C-10048217", "5312004127", "RC-RES1", "RESIDENTIAL", 7, "CURRENT",
             "2019-06-14", bill="BL-4009344811", bill_date="2026-01-20"),
        acct("1000388114", "C-10071990", "5312007781", "RC-RES1", "RESIDENTIAL", 7, "PENALTY_ASSESSED",
             "2015-03-11", bill="BL-4009812600", bill_date="2026-02-16"),
        acct("1000427781", "C-10081563", "5312009330", "RC-RES2", "RESIDENTIAL_LOW_INCOME", 7, "PAST_DUE",
             "2021-09-01", bill="BL-4009660442", bill_date="2026-01-16"),
        acct("1000550123", "C-10077341", "5312010001", "RC-MUN1", "MUNICIPAL", 12, "CURRENT",
             "2012-07-30", deposit=150.00, bill="BL-4009790115", bill_date="2026-02-05", tax_exempt=True),
    ]
    return {row.account_id: row for row in rows}


def _seed_reads() -> Dict[str, MeterRead]:
    def rd(rid, mid, pid, aid, rdate, prior, current, usage, status):
        return MeterRead(
            read_id=rid, meter_id=mid, premise_id=pid, account_id=aid, read_date=rdate,
            read_source="AMI", read_type="ACTUAL", prior_reading=prior, current_reading=current,
            usage=usage, uom="CCF", multiplier=1, status=status, created_at=f"{rdate}T06:00:00Z",
        )

    rows = [
        rd("RD-6000941188", "M-4471902", "5312004127", "1000248730", "2026-01-19", 1467, 1477, 10, "BILLED"),
        rd("RD-6000987654", "M-4471902", "5312004127", "1000248730", "2026-02-18", 1477, 1489, 12, "VALIDATED"),
        rd("RD-6000951020", "M-4472210", "5312007781", "1000388114", "2026-01-05", 2205, 2223, 18, "BILLED"),
        rd("RD-6000960011", "M-4472801", "5312009330", "1000427781", "2026-01-16", 880, 902, 22, "BILLED"),
        rd("RD-6000975002", "M-4473500", "5312010001", "1000550123", "2026-02-05", 51200, 51264, 64, "BILLED"),
    ]
    return {row.read_id: row for row in rows}


def _seed_bills() -> Dict[str, Bill]:
    def bill(bid, aid, bill_type, bdate, due, pstart, pend, rc, read_id, usage, total):
        days = (date.fromisoformat(pend) - date.fromisoformat(pstart)).days
        return Bill(
            bill_id=bid, account_id=aid, bill_type=bill_type, status="FINAL", bill_date=bdate,
            due_date=due, period_start=pstart, period_end=pend, days=days,
            read=BillRead(read_id=read_id, read_date=pend, read_type="ACTUAL", read_source="AMI",
                          prior_reading=0, current_reading=0, usage=usage, uom="CCF", estimated=False),
            rate_class_id=rc,
            charge_lines=[ChargeLine(line_number=1, charge_code="SVC_CHARGE", description="Customer charge",
                                     quantity=1.0, unit="MONTH", rate=round(total, 2), amount=round(total, 2))],
            usage_total=usage, usage_uom="CCF", subtotal=round(total, 2), minimum_bill_applied=False,
            previous_balance=0.0, payments_applied=0.0, late_fee=0.0, adjustments=0.0,
            total_due=round(total, 2), amount_due_now=round(total, 2), currency="USD",
            rendered_date=bdate, created_at=f"{bdate}T06:14:22Z",
        )

    rows = [
        bill("BL-4009344811", "1000248730", "REGULAR", "2026-01-20", "2026-02-10",
             "2025-12-18", "2026-01-18", "RC-RES1", "RD-6000941188", 10, 61.13),
        bill("BL-4009650021", "1000388114", "REGULAR", "2026-01-05", "2026-01-26",
             "2025-12-05", "2026-01-05", "RC-RES1", "RD-6000951020", 18, 94.61),
        bill("BL-4009812600", "1000388114", "PENALTY", "2026-02-16", "2026-03-09",
             "2026-02-16", "2026-02-16", "RC-RES1", None, 0, 2.00),
        bill("BL-4009660442", "1000427781", "REGULAR", "2026-01-16", "2026-02-06",
             "2025-12-16", "2026-01-16", "RC-RES2", "RD-6000960011", 22, 89.00),
        bill("BL-4009790115", "1000550123", "REGULAR", "2026-02-05", "2026-02-26",
             "2026-01-05", "2026-02-05", "RC-MUN1", "RD-6000975002", 64, 218.90),
    ]
    return {row.bill_id: row for row in rows}


def _seed_transactions() -> Dict[str, FinancialTransaction]:
    def tx(tid, aid, ftype, amount, pdate, due, open_amt, desc, bill=None, payment=None):
        return FinancialTransaction(
            transaction_id=tid, account_id=aid, ft_type=ftype, amount=round(amount, 2), currency="USD",
            posting_date=pdate, effective_date=pdate, due_date=due, status="POSTED",
            open_amount=round(open_amt, 2), aging_bucket="CURRENT",
            reference=TransactionReference(bill_id=bill, payment_id=payment),
            description=desc, created_by="desk_operator",
        )

    rows = [
        tx("FT-88007001", "1000550123", "DEPOSIT", 150.00, "2014-07-15", None, 0.0, "Security deposit received"),
        tx("FT-88009877", "1000248730", "BILL", 61.13, "2026-01-20", "2026-02-10", 0.0,
           "Water bill 12/18/2025 - 01/18/2026", bill="BL-4009344811"),
        tx("FT-88011209", "1000248730", "PAYMENT", -61.13, "2026-02-08", None, 0.0,
           "ACH payment - thank you", payment="PMT-7000123456"),
        tx("FT-88011005", "1000388114", "BILL", 94.61, "2026-01-05", "2026-01-26", 94.61,
           "Water bill 12/05/2025 - 01/05/2026", bill="BL-4009650021"),
        tx("FT-88014210", "1000388114", "LATE_FEE", 2.00, "2026-02-16", "2026-02-16", 2.00,
           "Late payment charge (1.5%)", bill="BL-4009812600"),
        tx("FT-88012040", "1000427781", "BILL", 89.00, "2026-01-16", "2026-02-06", 89.00,
           "Water bill 12/16/2025 - 01/16/2026", bill="BL-4009660442"),
        tx("FT-88013900", "1000550123", "BILL", 218.90, "2026-02-05", "2026-02-26", 218.90,
           "Water bill 01/05/2026 - 02/05/2026", bill="BL-4009790115"),
    ]
    return {row.transaction_id: row for row in rows}


def _seed_payments() -> Dict[str, Payment]:
    rows = [
        Payment(
            payment_id="PMT-7000123456", account_id="1000248730", amount=61.13,
            payment_date="2026-02-08", posted_date="2026-02-08", method="ACH", channel="AUTOPAY",
            confirmation_number="CNF-20260208-000311", status="SETTLED",
            applications=[PaymentApplication(bill_id="BL-4009344811",
                                             transaction_id="FT-88009877", amount_applied=61.13)],
            unapplied_amount=0.0, created_at="2026-02-08T11:02:44Z",
        ),
    ]
    return {row.payment_id: row for row in rows}


# --------------------------------------------------------------------------------------
# Main state model
# --------------------------------------------------------------------------------------

class WaterUtilityBillingState(BaseModel):
    """Complete state of the billing desk."""

    current_time: str = Field(default="2026-02-21T08:00:00Z", description="Current time as an ISO-8601 string")
    profile: UtilityProfile = Field(default_factory=UtilityProfile, description="Utility profile singleton")
    id_counters: Dict[str, int] = Field(
        default_factory=lambda: {
            "customer": 10090022, "account": 1000550123, "read": 6000987654, "bill": 4009812600,
            "transaction": 88014210, "payment": 7000123456, "adjustment": 5520, "notice": 417,
            "hold": 272, "plan": 917, "service_order": 1341,
        },
        description="Last-issued numeric ID per entity family")
    customers: Dict[str, Customer] = Field(default_factory=_seed_customers, description="Billing parties")
    premises: Dict[str, ServiceAddress] = Field(default_factory=_seed_premises, description="Service addresses")
    meters: Dict[str, Meter] = Field(default_factory=_seed_meters, description="Meter inventory projection")
    rate_classes: Dict[str, RateClassReference] = Field(default_factory=_seed_rate_classes, description="Tariff schedules")
    accounts: Dict[str, Account] = Field(default_factory=_seed_accounts, description="Billing agreements")
    reads: Dict[str, MeterRead] = Field(default_factory=_seed_reads, description="Meter reads")
    bills: Dict[str, Bill] = Field(default_factory=_seed_bills, description="Bills")
    transactions: Dict[str, FinancialTransaction] = Field(default_factory=_seed_transactions, description="Account ledger")
    payments: Dict[str, Payment] = Field(default_factory=_seed_payments, description="Payments")
    adjustments: Dict[str, Adjustment] = Field(default_factory=dict, description="Adjustments")
    notices: Dict[str, ShutoffNotice] = Field(default_factory=dict, description="Shutoff notices")
    holds: Dict[str, HardshipHold] = Field(default_factory=dict, description="Hardship holds")
    plans: Dict[str, PaymentPlan] = Field(default_factory=dict, description="Payment plans")
    service_orders: Dict[str, ServiceOrderRequest] = Field(default_factory=dict, description="Outbound service orders")


DATABASE_SCHEMA = [
    PostalAddress, ThirdPartyNotify, BusinessDayCalendar, UtilityProfile, RateTier, RateSurcharge,
    SeasonalSurcharge, RateClassReference, Customer, ServiceAddress, Meter, AutopaySettings,
    BudgetBilling, Account, ReadValidation, MeterRead, ChargeLine, BillRead, Bill,
    TransactionReference, FinancialTransaction, PaymentApplication, Payment, Adjustment,
    ProtectionCheck, ShutoffNotice, CertifyingProvider, HardshipHold, Installment, PaymentPlan,
    BillableCharge, ServiceOrderRequest, WaterUtilityBillingState,
]

# --------------------------------------------------------------------------------------
# Authoring policy and validation
# --------------------------------------------------------------------------------------

AUTHORING_POLICY = {
    "seed": [
        "/profile", "/id_counters",
        "/customers", "/premises", "/meters", "/rate_classes", "/accounts", "/reads", "/bills",
        "/transactions", "/payments", "/adjustments", "/notices", "/holds", "/plans",
        "/service_orders",
    ],
    "advance": [
        "/service_orders", "/reads", "/bills", "/transactions", "/notices", "/holds", "/plans",
        "/accounts", "/premises",
    ],
    "protected": [
        "/customers/*/customer_id", "/premises/*/premise_id", "/meters/*/meter_id",
        "/accounts/*/account_id", "/rate_classes/*/rate_class_id", "/bills/*/bill_id",
        "/reads/*/read_id",
    ],
    "collections": {
        "/customers": {"key": "customer_id", "counter": "/id_counters/customer",
                       "counter_prefix": "C-", "counter_offset": 1},
        "/premises": {"key": "premise_id"},
        "/meters": {"key": "meter_id"},
        "/rate_classes": {"key": "rate_class_id"},
        "/accounts": {"key": "account_id", "counter": "/id_counters/account", "counter_offset": 1},
        "/reads": {"key": "read_id", "counter": "/id_counters/read",
                   "counter_prefix": "RD-", "counter_offset": 1},
        "/bills": {"key": "bill_id", "counter": "/id_counters/bill",
                   "counter_prefix": "BL-", "counter_offset": 1},
        "/transactions": {"key": "transaction_id", "counter": "/id_counters/transaction",
                          "counter_prefix": "FT-", "counter_offset": 1},
        "/payments": {"key": "payment_id", "counter": "/id_counters/payment",
                      "counter_prefix": "PMT-", "counter_offset": 1},
        "/adjustments": {"key": "adjustment_id", "counter": "/id_counters/adjustment",
                         "counter_prefix": "ADJ-", "counter_offset": 1},
        "/notices": {"key": "notice_id", "counter": "/id_counters/notice", "counter_offset": 1,
                     "counter_pattern": r"^NTC-\d{4}-(\d{6})$"},
        "/holds": {"key": "hold_id", "counter": "/id_counters/hold",
                   "counter_prefix": "HLD-", "counter_offset": 1},
        "/plans": {"key": "plan_id", "counter": "/id_counters/plan",
                   "counter_prefix": "PLAN-", "counter_offset": 1},
        "/service_orders": {"key": "service_order_id", "counter": "/id_counters/service_order",
                            "counter_prefix": "SO-", "counter_offset": 1},
    },
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Validate an authored state transition for the billing desk.

    Raises ValueError when records are mis-keyed, links dangle, identity copies
    conflict or committed history is rewritten. Never mutates its inputs.
    """
    for coll, key_field in COLLECTION_KEYS.items():
        rows = after.get(coll) or {}
        for key, row in rows.items():
            if not isinstance(row, dict):
                raise ValueError(f"{coll}[{key}] must be an object with a {key_field}.")
            if row.get(key_field) != key:
                raise ValueError(
                    f"{coll}[{key}] stores {key_field}={row.get(key_field)!r}; a row must be stored "
                    f"under its own {key_field} (expected key {row.get(key_field)!r}).")

    customers = after.get("customers") or {}
    premises = after.get("premises") or {}
    meters = after.get("meters") or {}
    accounts = after.get("accounts") or {}
    rate_classes = after.get("rate_classes") or {}

    for key, row in premises.items():
        if row.get("owner_customer_id") and row["owner_customer_id"] not in customers:
            raise ValueError(f"premises[{key}].owner_customer_id {row['owner_customer_id']!r} is not a known customer.")
        if row.get("meter_id") and row["meter_id"] not in meters:
            raise ValueError(f"premises[{key}].meter_id {row['meter_id']!r} is not a known meter.")
    for key, row in meters.items():
        if row.get("premise_id") and row["premise_id"] not in premises:
            raise ValueError(f"meters[{key}].premise_id {row['premise_id']!r} is not a known premise.")
    for key, row in accounts.items():
        if row.get("customer_id") not in customers:
            raise ValueError(f"accounts[{key}].customer_id {row.get('customer_id')!r} is not a known customer.")
        if row.get("premise_id") not in premises:
            raise ValueError(f"accounts[{key}].premise_id {row.get('premise_id')!r} is not a known premise.")
        if row.get("rate_class_id") not in rate_classes:
            raise ValueError(f"accounts[{key}].rate_class_id {row.get('rate_class_id')!r} is not a known rate class.")
        named = row.get("open_notice_id"), row.get("active_plan_id")
        if named[0] and (after.get("notices") or {}).get(named[0], {}).get("account_id") != key:
            raise ValueError(f"accounts[{key}].open_notice_id {named[0]!r} does not belong to this account.")
        if named[1] and (after.get("plans") or {}).get(named[1], {}).get("account_id") != key:
            raise ValueError(f"accounts[{key}].active_plan_id {named[1]!r} does not belong to this account.")
        for hid in row.get("active_hold_ids") or []:
            if (after.get("holds") or {}).get(hid, {}).get("account_id") != key:
                raise ValueError(f"accounts[{key}].active_hold_ids entry {hid!r} does not belong to this account.")
    for key, row in (after.get("reads") or {}).items():
        if row.get("meter_id") and row["meter_id"] not in meters:
            raise ValueError(f"reads[{key}].meter_id {row['meter_id']!r} is not a known meter.")
        if row.get("account_id") and row["account_id"] not in accounts:
            raise ValueError(f"reads[{key}].account_id {row['account_id']!r} is not a known account.")
    for key, row in (after.get("bills") or {}).items():
        if row.get("account_id") not in accounts:
            raise ValueError(f"bills[{key}].account_id {row.get('account_id')!r} is not a known account.")
        if row.get("rate_class_id") not in rate_classes:
            raise ValueError(f"bills[{key}].rate_class_id {row.get('rate_class_id')!r} is not a known rate class.")
    for key, row in (after.get("transactions") or {}).items():
        if row.get("account_id") not in accounts:
            raise ValueError(f"transactions[{key}].account_id {row.get('account_id')!r} is not a known account.")
    for coll in ("payments", "adjustments", "notices", "holds", "plans", "service_orders"):
        for key, row in (after.get(coll) or {}).items():
            if row.get("account_id") not in accounts:
                raise ValueError(f"{coll}[{key}].account_id {row.get('account_id')!r} is not a known account.")

    if mode == "advance":
        for coll in ("customers", "accounts", "rate_classes", "payments", "adjustments"):
            new_keys = sorted(set(after.get(coll) or {}) - set(before.get(coll) or {}))
            if new_keys:
                raise ValueError(
                    f"advance mode may not create {coll} rows (user outcome / identity); offending keys: {new_keys}.")

    for key, row in (after.get("bills") or {}).items():
        old = (before.get("bills") or {}).get(key)
        if not old or old.get("status") != "FINAL":
            continue
        for field in ("charge_lines", "subtotal", "total_due", "bill_date", "period_start", "period_end"):
            if row.get(field) != old.get(field):
                raise ValueError(
                    f"bills[{key}].{field} is committed history (bill is FINAL) and may not change from "
                    f"{old.get(field)!r} to {row.get(field)!r}.")
    return None


def advance(state: dict, new_time: str) -> dict:
    """Apply the passage of time: expire holds and default abandoned payment plans."""
    return WaterUtilityBillingDesk(state)._advance(new_time).model_dump()


# --------------------------------------------------------------------------------------
# Environment
# --------------------------------------------------------------------------------------

class WaterUtilityBillingDesk:
    """Customer billing desk of the Millbrook Water Authority."""

    def __init__(self, config: dict):
        """Initialize the environment; ALL state lives in self.config."""
        self.config = WaterUtilityBillingState(**config)

    # ------------------------------------------------------------------ helpers

    def _today(self) -> str:
        return self.config.current_time[:10]

    def _today_date(self) -> date:
        return date.fromisoformat(self._today())

    def _err(self, code: str, message: str, **details) -> dict:
        ts = self.config.current_time
        req = "req-" + re.sub(r"[^0-9]", "", ts)[:14] + "-" + code.lower()[:16]
        return {"error": {"code": code, "message": message, "details": details,
                          "request_id": req, "timestamp": ts}}

    def _alloc(self, kind: str, prefix: str, width: int, taken: Dict[str, BaseModel]) -> str:
        counter = int(self.config.id_counters.get(kind, 0))
        n = counter + 1
        while f"{prefix}{n:0{width}d}" in taken:
            n += 1
        self.config.id_counters[kind] = n
        return f"{prefix}{n:0{width}d}"

    def _alloc_notice_id(self, year: int) -> str:
        n = int(self.config.id_counters.get("notice", 0)) + 1
        while f"NTC-{year}-{n:06d}" in self.config.notices:
            n += 1
        self.config.id_counters["notice"] = n
        return f"NTC-{year}-{n:06d}"

    def _in_moratorium(self, day: date) -> bool:
        p = self.config.profile
        mmdd = day.strftime("%m-%d")
        if p.moratorium_start <= p.moratorium_end:
            return p.moratorium_start <= mmdd <= p.moratorium_end
        return mmdd >= p.moratorium_start or mmdd <= p.moratorium_end

    def _is_lawful_termination_day(self, day: date) -> bool:
        p = self.config.profile
        if day.strftime("%A").upper() in p.prohibited_termination_weekdays:
            return False
        holidays = p.business_day_calendar.holidays
        if day.isoformat() in holidays:
            return False
        if p.prohibited_termination_before_holiday and (day + timedelta(days=1)).isoformat() in holidays:
            return False
        return True

    def _lawful_on_or_after(self, day: date) -> date:
        probe = day
        for _ in range(400):
            if self._is_lawful_termination_day(probe):
                return probe
            probe = probe + timedelta(days=1)
        return day

    def _next_business_day(self, day: date) -> date:
        p = self.config.profile
        probe = day
        for _ in range(60):
            if (probe.strftime("%A").upper() not in p.business_day_calendar.weekend
                    and probe.isoformat() not in p.business_day_calendar.holidays):
                return probe
            probe = probe + timedelta(days=1)
        return day

    def _next_read_date(self, billing_cycle: int) -> str:
        cycle = int(billing_cycle)
        start_day = ((cycle * 3) % 26) + 1
        end_day = min(start_day + 5, 28)
        today = self._today_date()
        candidate = today.replace(day=1) + timedelta(days=end_day - 1)
        if candidate < today:
            year = today.year + (1 if today.month == 12 else 0)
            month = 1 if today.month == 12 else today.month + 1
            candidate = date(year, month, 1) + timedelta(days=end_day - 1)
        return candidate.isoformat()

    def _add_months(self, day: date, months: int) -> date:
        month = day.month - 1 + months
        year = day.year + month // 12
        month = month % 12 + 1
        dayofmonth = min(day.day, 28)
        return date(year, month, dayofmonth)

    def _charge_tx(self, account_id: str, amount: float = 0.0) -> List[FinancialTransaction]:
        rows = [t for t in self.config.transactions.values()
                if t.account_id == account_id and t.ft_type in CHARGE_TYPES and t.status == "POSTED"]
        return sorted(rows, key=lambda t: (t.posting_date, t.transaction_id))

    def _open_charges(self, account_id: str) -> List[FinancialTransaction]:
        return [t for t in self._charge_tx(account_id) if t.open_amount > 0.0]

    def _credit_pool(self, account_id: str) -> float:
        """Unapplied account credit, counted exactly once from the ledger's negative-open entries."""
        return round(sum(-t.open_amount for t in self.config.transactions.values()
                         if t.account_id == account_id and t.status == "POSTED" and t.open_amount < 0.0), 2)

    def _total_due(self, account_id: str) -> float:
        return round(sum(t.open_amount for t in self._open_charges(account_id)) - self._credit_pool(account_id), 2)

    def _past_due(self, account_id: str, as_of: str) -> float:
        return round(sum(t.open_amount for t in self._open_charges(account_id)
                         if t.due_date and t.due_date < as_of), 2)

    def _oldest_past_due(self, account_id: str, as_of: str) -> Optional[str]:
        due = [t.due_date for t in self._open_charges(account_id) if t.due_date and t.due_date < as_of]
        return min(due) if due else None

    def _aging(self, account_id: str, as_of: str) -> Dict[str, float]:
        buckets = {"CREDIT": 0.0, "CURRENT": 0.0, "DAYS_1_30": 0.0, "DAYS_31_60": 0.0,
                   "DAYS_61_90": 0.0, "DAYS_OVER_90": 0.0}
        credit = self._credit_pool(account_id)
        if credit > 0:
            buckets["CREDIT"] = round(credit, 2)
        for t in self._open_charges(account_id):
            if not t.due_date or t.due_date >= as_of:
                key = "CURRENT"
            else:
                days = (date.fromisoformat(as_of) - date.fromisoformat(t.due_date)).days
                if days <= 30:
                    key = "DAYS_1_30"
                elif days <= 60:
                    key = "DAYS_31_60"
                elif days <= 90:
                    key = "DAYS_61_90"
                else:
                    key = "DAYS_OVER_90"
            buckets[key] = round(buckets[key] + t.open_amount, 2)
        return buckets

    def _aging_bucket(self, tx: FinancialTransaction, as_of: str) -> str:
        if tx.amount < 0 and tx.open_amount <= 0:
            return "CREDIT"
        if not tx.due_date or tx.due_date >= as_of:
            return "CURRENT"
        days = (date.fromisoformat(as_of) - date.fromisoformat(tx.due_date)).days
        if days <= 30:
            return "DAYS_1_30"
        if days <= 60:
            return "DAYS_31_60"
        if days <= 90:
            return "DAYS_61_90"
        return "DAYS_OVER_90"

    def _active_holds(self, account_id: str, as_of: str) -> List[HardshipHold]:
        out = []
        for hid in self.config.accounts[account_id].active_hold_ids:
            hold = self.config.holds.get(hid)
            if hold and hold.status == "ACTIVE" and hold.start_date <= as_of <= hold.expiry_date:
                out.append(hold)
        return sorted(out, key=lambda h: h.hold_id)

    def _protective_reasons(self, account: Account, as_of: str) -> List[dict]:
        reasons: List[dict] = []
        for hold in self._active_holds(account.account_id, as_of):
            entry = {"type": hold.hold_type, "hold_id": hold.hold_id, "start_date": hold.start_date,
                     "expiry_date": hold.expiry_date}
            if hold.certifying_provider is not None:
                entry["certifying_provider"] = {"name": hold.certifying_provider.name,
                                                "license_number": hold.certifying_provider.license_number}
            reasons.append(entry)
        if self._in_moratorium(date.fromisoformat(as_of)):
            cust = self.config.customers.get(account.customer_id)
            basis: List[str] = []
            if cust is not None and cust.liheap_enrolled:
                basis.append("LIHEAP_ENROLLED")
            if cust is not None and cust.lifeline_protected:
                basis.append("LIFELINE_PROTECTED")
            for hold in self._active_holds(account.account_id, as_of):
                if hold.hold_type in ("LIHEAP_ENROLLED", "LIHWAP_ENROLLED") and hold.hold_type not in basis:
                    basis.append(hold.hold_type)
            if basis:
                reasons.append({"type": "MORATORIUM_WINDOW", "basis": sorted(basis)[0],
                                "window_start": f"{as_of[:4]}-{self.config.profile.moratorium_start}",
                                "window_end": f"{as_of[:4]}-{self.config.profile.moratorium_end}",
                                "citation": "52 Pa. Code Ch. 14 winter moratorium"})
        premise = self.config.premises.get(account.premise_id)
        if premise is not None and premise.critical_customer_flag:
            reasons.append({"type": "CRITICAL_CUSTOMER", "premise_id": premise.premise_id,
                            "citation": "Critical customer / life-support protection"})
        plan = self.config.plans.get(account.active_plan_id) if account.active_plan_id else None
        if plan is not None and plan.status == "ACTIVE" and plan.missed_installments < 2:
            reasons.append({"type": "PLAN_IN_GOOD_STANDING", "plan_id": plan.plan_id})
        return reasons

    def _earliest_lawful_notice_date(self, account: Account, as_of: str) -> str:
        reasons = self._protective_reasons(account, as_of)
        if not reasons:
            return self._lawful_on_or_after(date.fromisoformat(as_of)).isoformat()
        horizon = date.fromisoformat(as_of)
        for hold in self._active_holds(account.account_id, as_of):
            end = date.fromisoformat(hold.expiry_date)
            horizon = max(horizon, end)
        if self._in_moratorium(date.fromisoformat(as_of)):
            year = date.fromisoformat(as_of).year
            end = date.fromisoformat(f"{year}-{self.config.profile.moratorium_end}")
            if end < date.fromisoformat(as_of):
                end = date.fromisoformat(f"{year + 1}-{self.config.profile.moratorium_end}")
            horizon = max(horizon, end)
        return self._lawful_on_or_after(horizon + timedelta(days=1)).isoformat()

    def _compute_stage(self, account: Account, as_of: str) -> str:
        if account.service_status == "CLOSED":
            return account.delinquency_stage
        if account.service_status == "SUSPENDED":
            return "SUSPENDED"
        past_due = self._past_due(account.account_id, as_of)
        if account.delinquency_stage in ("SUSPENDED", "RESTORED") and past_due <= 0.0:
            return account.delinquency_stage
        if account.open_notice_id:
            notice = self.config.notices.get(account.open_notice_id)
            if notice is not None and notice.status not in TERMINAL_NOTICE_STATUSES:
                return "NOTICE_ISSUED"
        if past_due <= 0.0:
            return "CURRENT"
        oldest = self._oldest_past_due(account.account_id, as_of)
        days = (date.fromisoformat(as_of) - date.fromisoformat(oldest)).days if oldest else 0
        if days <= 0:
            return "CURRENT"
        if days <= self.config.profile.late_fee_grace_days:
            return "PAST_DUE"
        if (past_due >= self.config.profile.minimum_arrearage_for_notice
                and not self._protective_reasons(account, as_of)):
            return "NOTICE_READY"
        return "PENALTY_ASSESSED"

    def _rate(self, rate_class: RateClassReference, usage: int, period_end: str) -> dict:
        lines: List[ChargeLine] = []
        lines.append(ChargeLine(line_number=1, charge_code="SVC_CHARGE",
                                description="Customer charge", quantity=1.0, unit="MONTH",
                                rate=round(rate_class.fixed_charge, 2),
                                amount=round(rate_class.fixed_charge, 2)))
        commodity = 0.0
        remaining = float(usage)
        for tier in sorted(rate_class.tiers, key=lambda t: t.tier):
            if remaining <= 0:
                break
            capacity = (tier.to_units - tier.from_units) if tier.to_units is not None else remaining
            quantity = min(remaining, float(capacity))
            if quantity <= 0:
                continue
            amount = round(quantity * tier.rate_per_unit, 2)
            lines.append(ChargeLine(line_number=len(lines) + 1, charge_code=f"COMM_TIER_{tier.tier}",
                                    description=f"Water usage - block {tier.tier}", quantity=round(quantity, 2),
                                    unit=rate_class.uom, rate=tier.rate_per_unit, amount=amount))
            commodity = round(commodity + amount, 2)
            remaining = round(remaining - quantity, 2)
        mmdd = period_end[5:10]
        seasonal_active = [s for s in rate_class.seasonal_periods if s.start_md <= mmdd <= s.end_md]
        for surcharge in list(rate_class.surcharges) + list(seasonal_active):
            if surcharge.basis == "PERCENT_OF_COMMODITY":
                amount = round(commodity * surcharge.value, 2)
                quantity, unit, rate = commodity, "USD", surcharge.value
            elif surcharge.basis == "PER_UNIT":
                amount = round(float(usage) * surcharge.value, 2)
                quantity, unit, rate = float(usage), rate_class.uom, surcharge.value
            else:
                amount = round(surcharge.value, 2)
                quantity, unit, rate = 1.0, "ACCOUNT", surcharge.value
            lines.append(ChargeLine(line_number=len(lines) + 1, charge_code=surcharge.code,
                                    description=surcharge.description, quantity=round(quantity, 2),
                                    unit=unit, rate=rate, amount=amount))
        if rate_class.fire_protection_charge > 0:
            lines.append(ChargeLine(line_number=len(lines) + 1, charge_code="FIRE_PROTECTION",
                                    description="Private fire protection charge", quantity=1.0,
                                    unit="ACCOUNT", rate=rate_class.fire_protection_charge,
                                    amount=round(rate_class.fire_protection_charge, 2)))
        subtotal = round(sum(line.amount for line in lines), 2)
        minimum_applied = False
        if subtotal < rate_class.minimum_bill:
            lines.append(ChargeLine(line_number=len(lines) + 1, charge_code="MINIMUM_BILL",
                                    description="Minimum bill adjustment", quantity=1.0, unit="ACCOUNT",
                                    rate=0.0, amount=round(rate_class.minimum_bill - subtotal, 2)))
            subtotal = round(rate_class.minimum_bill, 2)
            minimum_applied = True
        return {"charge_lines": lines, "subtotal": subtotal, "minimum_bill_applied": minimum_applied}

    def _take_credit(self, account_id: str, amount: float) -> float:
        """Consume the ledger's unapplied credit, keeping the payment record in step."""
        remaining = round(amount, 2)
        credits = sorted([t for t in self.config.transactions.values()
                          if t.account_id == account_id and t.status == "POSTED" and t.open_amount < 0],
                         key=lambda t: (t.posting_date, t.transaction_id))
        for tx in credits:
            if remaining <= 0:
                break
            take = min(-tx.open_amount, remaining)
            tx.open_amount = round(tx.open_amount + take, 2)
            remaining = round(remaining - take, 2)
            if tx.reference.payment_id:
                payment = self.config.payments.get(tx.reference.payment_id)
                if payment is not None and payment.unapplied_amount > 0:
                    payment.unapplied_amount = round(max(0.0, payment.unapplied_amount - take), 2)
        return round(amount - remaining, 2)

    def _apply_to_charges(self, account_id: str, amount: float,
                          bill_ids: Optional[List[str]] = None) -> dict:
        remaining = round(amount, 2)
        applications: List[PaymentApplication] = []
        for tx in self._open_charges(account_id):
            if remaining <= 0:
                break
            if bill_ids is not None and (tx.reference.bill_id or "") not in bill_ids:
                continue
            take = min(tx.open_amount, remaining)
            tx.open_amount = round(tx.open_amount - take, 2)
            remaining = round(remaining - take, 2)
            applications.append(PaymentApplication(bill_id=tx.reference.bill_id or "",
                                                    transaction_id=tx.transaction_id,
                                                    amount_applied=round(take, 2)))
        applied = round(amount - remaining, 2)
        return {"applications": applications, "applied": applied, "unapplied": round(remaining, 2)}

    def _select_read(self, account: Account, period_start: str, period_end: str,
                     read_id: Optional[str]) -> Optional[MeterRead]:
        if read_id:
            read = self.config.reads.get(read_id)
            if read is None or read.status != "VALIDATED":
                return None
            if read.account_id and read.account_id != account.account_id:
                return None
            return read
        candidates = [r for r in self.config.reads.values()
                      if r.account_id == account.account_id and r.status == "VALIDATED"
                      and period_start <= r.read_date <= period_end]
        if not candidates:
            return None
        return sorted(candidates, key=lambda r: (r.read_date, r.read_id))[-1]

    def _build_bill(self, account: Account, bill_type: str, period_start: str, period_end: str,
                    read: MeterRead, dry_run: bool):
        rate_class = self.config.rate_classes[account.rate_class_id]
        rating = self._rate(rate_class, read.usage, period_end)
        previous_balance = round(sum(t.open_amount for t in self._open_charges(account.account_id)), 2)
        available = self._credit_pool(account.account_id)
        payments_applied = round(min(available, rating["subtotal"]), 2)
        amount = round(rating["subtotal"], 2)
        total_due = round(amount + previous_balance - payments_applied, 2)
        days = (date.fromisoformat(period_end) - date.fromisoformat(period_start)).days
        bill_id = "DRY-RUN" if dry_run else self._alloc("bill", "BL-", 10, self.config.bills)
        bill = Bill(
            bill_id=bill_id, account_id=account.account_id, bill_type=bill_type, status="FINAL",
            bill_date=self._today(),
            due_date=(self._today_date() + timedelta(days=self.config.profile.bill_due_days)).isoformat(),
            period_start=period_start, period_end=period_end, days=days,
            read=BillRead(read_id=read.read_id, read_date=read.read_date, read_type=read.read_type,
                          read_source=read.read_source, prior_reading=read.prior_reading,
                          current_reading=read.current_reading, usage=read.usage,
                          uom=read.uom, estimated=read.read_type == "ESTIMATED"),
            rate_class_id=account.rate_class_id, charge_lines=rating["charge_lines"],
            usage_total=read.usage, usage_uom=read.uom, subtotal=rating["subtotal"],
            minimum_bill_applied=rating["minimum_bill_applied"], previous_balance=previous_balance,
            payments_applied=payments_applied, late_fee=0.0, adjustments=0.0,
            total_due=total_due, amount_due_now=round(amount - payments_applied, 2),
            currency=self.config.profile.currency, rendered_date=self._today(),
            created_at=self.config.current_time,
        )
        return bill

    def _post_bill(self, account: Account, bill: Bill, read: Optional[MeterRead],
                   take_credit: bool = True) -> FinancialTransaction:
        applied = self._take_credit(account.account_id, bill.payments_applied) if take_credit else 0.0
        amount = round(bill.subtotal + bill.late_fee + bill.adjustments, 2)
        tx_id = self._alloc("transaction", "FT-", 8, self.config.transactions)
        bill.ledger_transaction_id = tx_id
        self.config.bills[bill.bill_id] = bill
        tx = FinancialTransaction(
            transaction_id=tx_id, account_id=account.account_id, ft_type="BILL",
            amount=amount, currency=self.config.profile.currency, posting_date=self._today(),
            effective_date=self._today(), due_date=bill.due_date, status="POSTED",
            open_amount=round(amount - applied, 2), aging_bucket="CURRENT",
            reference=TransactionReference(bill_id=bill.bill_id),
            description=f"Water bill {bill.period_start} - {bill.period_end}",
            created_by="desk_operator",
        )
        self.config.transactions[tx_id] = tx
        if read is not None:
            read.status = "BILLED"
        account.last_bill_id = bill.bill_id
        account.last_bill_date = bill.bill_date
        account.service_status = "ACTIVE" if account.service_status == "PENDING" else account.service_status
        account.delinquency_stage = self._compute_stage(account, self._today())
        account.updated_at = self.config.current_time
        return tx

    def _cancel_pending_orders(self, account_id: str, order_type: Optional[str] = None) -> List[str]:
        cancelled: List[str] = []
        for order in sorted(self.config.service_orders.values(), key=lambda o: o.service_order_id):
            if order.account_id != account_id or order.status not in OPEN_ORDER_STATUSES:
                continue
            if order_type and order.order_type != order_type:
                continue
            order.status = "CANCELLED"
            cancelled.append(order.service_order_id)
        return cancelled

    def _estimate_read(self, account: Account, period_end: str) -> Optional[MeterRead]:
        meter = self.config.meters.get(self.config.premises[account.premise_id].meter_id)
        if meter is None:
            return None
        history = [r for r in self.config.reads.values() if r.meter_id == meter.meter_id and r.status != "VOID"]
        history.sort(key=lambda r: (r.read_date, r.read_id))
        prior = history[-1].current_reading if history else 0
        usage = int(self.config.profile.estimated_charge_for_unread)
        read_id = self._alloc("read", "RD-", 10, self.config.reads)
        return MeterRead(
            read_id=read_id, meter_id=meter.meter_id, premise_id=account.premise_id,
            account_id=account.account_id, read_date=period_end, read_source="ESTIMATE",
            read_type="ESTIMATED", prior_reading=prior,
            current_reading=prior + usage // max(meter.multiplier, 1), usage=usage, uom=meter.uom,
            multiplier=meter.multiplier,
            validation=ReadValidation(messages=["Estimated for an unread period"]),
            status="VALIDATED", created_at=self.config.current_time,
        )

    def _deadline(self, index: int, category: str, entity_type: str, entity_id: str,
                  account_id: Optional[str], obligation: str, basis_date: str, due_date: str,
                  as_of: str, consequence: str, rule: str) -> dict:
        days_remaining = (date.fromisoformat(due_date) - date.fromisoformat(as_of)).days
        if days_remaining < 0:
            status = "OVERDUE"
        elif days_remaining == 0:
            status = "DUE_TODAY"
        else:
            status = "UPCOMING"
        return {
            "deadline_id": f"DL-{as_of[:4]}-{index:06d}",
            "category": category,
            "entity_type": entity_type,
            "entity_id": entity_id,
            "account_id": account_id,
            "obligation": obligation,
            "basis_date": basis_date,
            "due_date": due_date,
            "days_remaining": days_remaining,
            "status": status,
            "consequence": consequence,
            "rule": rule,
        }

    def _reference_tables(self) -> Dict[str, list]:
        profile = self.config.profile
        cycles = [{"cycle": c, "route_codes": [f"R-{c:02d}A"],
                   "read_start_day": ((c * 3) % 26) + 1,
                   "read_end_day": min(((c * 3) % 26) + 6, 28),
                   "bill_date": "on cycle close",
                   "due_date": f"+{profile.bill_due_days} days"} for c in range(1, profile.billing_cycle_count + 1)]
        return {
            "account_type": REFERENCE_TABLES["account_type"],
            "premise_type": REFERENCE_TABLES["premise_type"],
            "uom_code": REFERENCE_TABLES["uom_code"],
            "read_source": REFERENCE_TABLES["read_source"],
            "read_type": REFERENCE_TABLES["read_type"],
            "read_status": REFERENCE_TABLES["read_status"],
            "payment_method": REFERENCE_TABLES["payment_method"],
            "payment_channel": REFERENCE_TABLES["payment_channel"],
            "payment_status": REFERENCE_TABLES["payment_status"],
            "adjustment_reason": REFERENCE_TABLES["adjustment_reason"],
            "hold_type": REFERENCE_TABLES["hold_type"],
            "notice_type": REFERENCE_TABLES["notice_type"],
            "notice_status": REFERENCE_TABLES["notice_status"],
            "notice_delivery_method": REFERENCE_TABLES["notice_delivery_method"],
            "service_order_type": REFERENCE_TABLES["service_order_type"],
            "service_order_result": REFERENCE_TABLES["service_order_result"],
            "transaction_type": REFERENCE_TABLES["transaction_type"],
            "aging_bucket": REFERENCE_TABLES["aging_bucket"],
            "delinquency_stage": REFERENCE_TABLES["delinquency_stage"],
            "deadline_type": REFERENCE_TABLES["deadline_type"],
            "billing_cycle": cycles,
            "holiday_calendar": {"weekend": profile.business_day_calendar.weekend,
                                 "holidays": profile.business_day_calendar.holidays},
            "supervisor_roster": SUPERVISOR_ROSTER,
        }

    # ------------------------------------------------------------------ reference tools

    @tool
    def get_utility_profile(self) -> dict:
        """Return the utility profile: identity, the clock, and every window, fee and limit.

        Returns:
            Dictionary of profile parameters plus today, derived from current_time.
        """
        profile = self.config.profile
        out = profile.model_dump()
        out["today"] = self._today()
        out["moratorium"] = {"start": profile.moratorium_start, "end": profile.moratorium_end,
                             "basis": list(profile.moratorium_basis)}
        return out

    @tool
    def get_reference_data(self, table: Optional[str] = None) -> dict:
        """Return controlled vocabularies, or the catalogue of available tables.

        Args:
            table: Reference table name; omit for the table index.

        Returns:
            Dictionary with the requested entries, or the table index.
        """
        tables = self._reference_tables()
        if table is None:
            return {"tables": sorted(tables.keys())}
        if table not in tables:
            valid_tables = sorted(tables.keys())
            return self._err("UNKNOWN_REFERENCE_TABLE",
                             f"Reference table '{table}' is not defined; valid tables are: "
                             f"{', '.join(valid_tables)}.",
                             table=table, valid_tables=valid_tables, available=valid_tables)
        return {"table": table, "entries": tables[table]}

    @tool
    def list_rate_classes(self, customer_class: Optional[str] = None, uom: Optional[str] = None,
                          effective_on: Optional[str] = None, status: Optional[str] = "ACTIVE") -> dict:
        """List tariff schedules with their tiers, surcharges and minimum bill.

        Args:
            customer_class: Filter by eligible account type.
            uom: Filter by billing unit.
            effective_on: Return tariffs whose window covers this ISO date.
            status: Filter by ACTIVE, SUPERSEDED or PENDING.

        Returns:
            Dictionary with the matching rate classes and a count.
        """
        if effective_on is not None:
            try:
                date.fromisoformat(effective_on)
            except ValueError:
                return self._err("INVALID_DATE", f"effective_on '{effective_on}' is not an ISO date.",
                                 effective_on=effective_on)
        rows = []
        for rc in sorted(self.config.rate_classes.values(), key=lambda r: r.rate_class_id):
            if customer_class and rc.customer_class != customer_class:
                continue
            if uom and rc.uom != uom:
                continue
            if status and rc.status != status:
                continue
            if effective_on:
                if rc.effective_date > effective_on:
                    continue
                if rc.expiration_date and rc.expiration_date < effective_on:
                    continue
            rows.append(rc.model_dump())
        return {"rate_classes": rows, "count": len(rows)}

    # ------------------------------------------------------------------ counterparty / premises

    @tool
    def search_service_addresses(self, address_query: Optional[str] = None, route_code: Optional[str] = None,
                                 billing_cycle: Optional[int] = None, premise_type: Optional[str] = None,
                                 meter_id: Optional[str] = None, include_inactive: bool = False,
                                 page: int = 1, page_size: int = 25) -> dict:
        """Find premise ids for account creation, notices and service orders.

        Args:
            address_query: Free-text match on street, city or postal code.
            route_code: Meter-reading route filter.
            billing_cycle: Billing cycle filter.
            premise_type: Premise type filter.
            meter_id: Premises carrying this meter.
            include_inactive: Include INACTIVE or VACANT premises.
            page: Page number, 1-based.
            page_size: Results per page.

        Returns:
            Paged dictionary of matching premises.
        """
        if page < 1 or page_size < 1 or page_size > 200:
            return self._err("INVALID_PAGE", "page must be >= 1 and page_size between 1 and 200.",
                             page=page, page_size=page_size)
        rows = []
        for premise in sorted(self.config.premises.values(), key=lambda p: p.premise_id):
            if not include_inactive and premise.service_status in ("INACTIVE", "VACANT"):
                continue
            if route_code and premise.route_code != route_code:
                continue
            if billing_cycle is not None and premise.billing_cycle != billing_cycle:
                continue
            if premise_type and premise.premise_type != premise_type:
                continue
            if meter_id and premise.meter_id != meter_id:
                continue
            if address_query:
                blob = " ".join([premise.address_line1, premise.city, premise.postal_code]).lower()
                if address_query.lower() not in blob:
                    continue
            rows.append({"premise_id": premise.premise_id, "address_line1": premise.address_line1,
                         "city": premise.city, "state": premise.state, "postal_code": premise.postal_code,
                         "route_code": premise.route_code, "billing_cycle": premise.billing_cycle,
                         "premise_type": premise.premise_type, "occupancy": premise.occupancy,
                         "service_status": premise.service_status, "meter_id": premise.meter_id,
                         "critical_customer_flag": premise.critical_customer_flag})
        total = len(rows)
        start = (page - 1) * page_size
        return {"premises": rows[start:start + page_size], "page": page, "page_size": page_size,
                "total": total, "has_more": start + page_size < total}

    def _customer_summary(self, customer: Customer, include_accounts: bool) -> dict:
        out = customer.model_dump()
        if include_accounts:
            summary = []
            for account in sorted(self.config.accounts.values(), key=lambda a: a.account_id):
                if account.customer_id != customer.customer_id:
                    continue
                summary.append({"account_id": account.account_id, "service_status": account.service_status,
                                "total_due": self._total_due(account.account_id)})
            out["accounts"] = summary
        return out

    @tool
    def get_customer(self, customer_id: Optional[str] = None, query: Optional[str] = None,
                     include_accounts: bool = False) -> dict:
        """Read a billing party by id, or search customers by name, address or phone.

        Args:
            customer_id: Customer to read.
            query: Name/address/phone search when no id is given.
            include_accounts: Include an account summary.

        Returns:
            Dictionary with the customer (or customers) and optional accounts.
        """
        if customer_id:
            customer = self.config.customers.get(customer_id)
            if customer is None:
                return self._err("CUSTOMER_NOT_FOUND", f"No customer with id {customer_id}.",
                                 customer_id=customer_id)
            return self._customer_summary(customer, include_accounts)
        rows = []
        needle = (query or "").lower()
        for customer in sorted(self.config.customers.values(), key=lambda c: c.customer_id):
            blob = " ".join([customer.display_name, customer.first_name, customer.last_name,
                             customer.organization_name or "", customer.email or "",
                             customer.phone_primary or "", customer.mailing_address.line1,
                             customer.mailing_address.city, customer.mailing_address.postal_code]).lower()
            if needle and needle not in blob:
                continue
            rows.append(self._customer_summary(customer, include_accounts))
        return {"customers": rows, "count": len(rows)}

    @tool
    def create_customer(self, customer_type: Optional[str] = None, first_name: Optional[str] = None,
                        last_name: Optional[str] = None, organization_name: Optional[str] = None,
                        email: Optional[str] = None, phone_primary: Optional[str] = None,
                        mailing_address: Optional[dict] = None, language_preference: str = "EN",
                        tax_id_masked: Optional[str] = None, liheap_enrolled: bool = False,
                        third_party_notify: Optional[dict] = None) -> dict:
        """Onboard a new billing party so an account can be opened at a premise.

        Args:
            customer_type: account_type enum.
            first_name: Given name or contact first name.
            last_name: Family name.
            organization_name: Organization name for commercial/municipal customers.
            email: e-Bill delivery address.
            phone_primary: Primary phone.
            mailing_address: {line1, line2, city, state, postal_code}.
            language_preference: EN or ES.
            tax_id_masked: Masked tax identifier.
            liheap_enrolled: Low-income assistance enrolment.
            third_party_notify: {name, address, phone} third-party notice recipient.

        Returns:
            Dictionary with the created customer_id and summary.
        """
        if customer_type not in REFERENCE_TABLES["account_type"]:
            return self._err("VALIDATION_ERROR", f"Unknown customer_type '{customer_type}'.",
                             customer_type=customer_type,
                             allowed=REFERENCE_TABLES["account_type"])
        if language_preference not in ("EN", "ES"):
            return self._err("VALIDATION_ERROR", "language_preference must be EN or ES.",
                             language_preference=language_preference)
        for label, value in (("first_name", first_name), ("last_name", last_name),
                             ("organization_name", organization_name), ("email", email),
                             ("phone_primary", phone_primary), ("tax_id_masked", tax_id_masked)):
            if value is not None and not isinstance(value, str):
                return self._err("VALIDATION_ERROR", f"{label} must be a string.", **{label: value})
        if not (first_name or "").strip() and not (organization_name or "").strip():
            return self._err("VALIDATION_ERROR", "A first_name or an organization_name is required.",
                             first_name=first_name, organization_name=organization_name)
        if mailing_address is not None and not isinstance(mailing_address, dict):
            return self._err("VALIDATION_ERROR",
                             "mailing_address must be an object {line1, line2, city, state, postal_code}.",
                             mailing_address=mailing_address)
        if third_party_notify is not None and not isinstance(third_party_notify, dict):
            return self._err("VALIDATION_ERROR", "third_party_notify must be an object {name, address, phone}.",
                             third_party_notify=third_party_notify)
        try:
            address = PostalAddress(**(mailing_address or {}))
        except ValidationError as exc:
            return self._err("VALIDATION_ERROR", "mailing_address was rejected.", problem=str(exc),
                             mailing_address=mailing_address)
        third_party = None
        if third_party_notify:
            try:
                third_party = ThirdPartyNotify(**third_party_notify)
            except ValidationError as exc:
                return self._err("VALIDATION_ERROR", "third_party_notify was rejected.", problem=str(exc),
                                 third_party_notify=third_party_notify)
        display = organization_name.strip() if organization_name else f"{(first_name or '').strip()} {(last_name or '').strip()}".strip()
        for existing in sorted(self.config.customers.values(), key=lambda c: c.customer_id):
            same_party = (existing.display_name.lower() == display.lower()
                          and existing.mailing_address.line1.lower() == address.line1.lower()
                          and existing.customer_type == customer_type)
            if same_party:
                return self._err("DUPLICATE_CUSTOMER",
                                 "A customer with this name and mailing address already exists.",
                                 existing_customer_id=existing.customer_id)
        customer_id = self._alloc("customer", "C-", 8, self.config.customers)
        customer = Customer(
            customer_id=customer_id, customer_type=customer_type, first_name=(first_name or "").strip(),
            last_name=(last_name or "").strip(), organization_name=organization_name,
            display_name=display, email=email, phone_primary=phone_primary, mailing_address=address,
            language_preference=language_preference, tax_id_masked=tax_id_masked,
            liheap_enrolled=liheap_enrolled, lifeline_protected=False, third_party_notify=third_party,
            paperless=False, status="ACTIVE", created_at=self.config.current_time,
        )
        self.config.customers[customer_id] = customer
        return {"customer_id": customer_id, "customer_type": customer.customer_type,
                "display_name": customer.display_name, "status": customer.status,
                "created_at": customer.created_at}

    # ------------------------------------------------------------------ accounts

    @tool
    def search_accounts(self, customer_id: Optional[str] = None, address_query: Optional[str] = None,
                        account_number: Optional[str] = None, service_status: Optional[str] = None,
                        billing_cycle: Optional[int] = None, delinquency_stage: Optional[str] = None,
                        balance_due_min: Optional[float] = None, page: int = 1,
                        page_size: int = 25) -> dict:
        """The operator work queue: find accounts by customer, address, status, cycle or stage.

        Args:
            customer_id: Filter to one customer's accounts.
            address_query: Free-text match on the premise address.
            account_number: Exact account number.
            service_status: PENDING, ACTIVE, SUSPENDED or CLOSED.
            billing_cycle: Billing cycle filter.
            delinquency_stage: Delinquency stage filter.
            balance_due_min: Only accounts whose total due is at least this.
            page: Page number, 1-based.
            page_size: Results per page.

        Returns:
            Paged dictionary of accounts with a live balance summary.
        """
        if page < 1 or page_size < 1 or page_size > 200:
            return self._err("INVALID_PAGE", "page must be >= 1 and page_size between 1 and 200.",
                             page=page, page_size=page_size)
        today = self._today()
        rows = []
        for account in sorted(self.config.accounts.values(), key=lambda a: a.account_id):
            if customer_id and account.customer_id != customer_id:
                continue
            if account_number and account.account_id != account_number:
                continue
            if service_status and account.service_status != service_status:
                continue
            if billing_cycle is not None and account.billing_cycle != billing_cycle:
                continue
            if delinquency_stage and account.delinquency_stage != delinquency_stage:
                continue
            premise = self.config.premises.get(account.premise_id)
            if address_query:
                blob = " ".join([premise.address_line1 if premise else "", premise.city if premise else "",
                                 premise.postal_code if premise else ""]).lower()
                if address_query.lower() not in blob:
                    continue
            total_due = self._total_due(account.account_id)
            past_due = self._past_due(account.account_id, today)
            if balance_due_min is not None and total_due < balance_due_min:
                continue
            oldest = self._oldest_past_due(account.account_id, today)
            days_past_due = (date.fromisoformat(today) - date.fromisoformat(oldest)).days if oldest else 0
            rows.append({"account_id": account.account_id, "customer_id": account.customer_id,
                         "premise_id": account.premise_id, "account_type": account.account_type,
                         "service_status": account.service_status, "billing_cycle": account.billing_cycle,
                         "rate_class_id": account.rate_class_id,
                         "delinquency_stage": account.delinquency_stage, "total_due": total_due,
                         "past_due": past_due, "days_past_due": max(days_past_due, 0),
                         "open_notice_id": account.open_notice_id, "active_plan_id": account.active_plan_id})
        total = len(rows)
        start = (page - 1) * page_size
        return {"accounts": rows[start:start + page_size], "page": page, "page_size": page_size,
                "total": total, "has_more": start + page_size < total}

    def _account_view(self, account: Account, include: Optional[List[str]]) -> dict:
        sections = set(include) if include else {"all"}
        want_all = "all" in sections or include is None
        today = self._today()
        customer = self.config.customers.get(account.customer_id)
        premise = self.config.premises.get(account.premise_id)
        meter = self.config.meters.get(premise.meter_id) if premise else None
        out = {
            "account_id": account.account_id, "account_number": account.account_id,
            "account_type": account.account_type, "service_status": account.service_status,
            "start_date": account.start_date, "billing_cycle": account.billing_cycle,
            "currency": self.config.profile.currency, "deposit": {
                "deposit_required": account.deposit_required, "deposit_held": account.deposit_held,
                "deposit_interest_accrued": account.deposit_interest_accrued},
            "autopay": account.autopay.model_dump(),
            "budget_billing": account.budget_billing.model_dump(),
            "active_plan_id": account.active_plan_id, "open_notice_id": account.open_notice_id,
            "active_hold_ids": list(account.active_hold_ids),
        }
        if want_all or "customer" in sections:
            out["customer"] = ({"customer_id": customer.customer_id, "display_name": customer.display_name,
                                "customer_type": customer.customer_type,
                                "liheap_enrolled": customer.liheap_enrolled,
                                "lifeline_protected": customer.lifeline_protected} if customer else None)
        if want_all or "premise" in sections:
            out["premise"] = ({"premise_id": premise.premise_id, "address_line1": premise.address_line1,
                               "city": premise.city, "state": premise.state,
                               "postal_code": premise.postal_code, "route_code": premise.route_code,
                               "billing_cycle": premise.billing_cycle, "premise_type": premise.premise_type,
                               "occupancy": premise.occupancy, "service_status": premise.service_status,
                               "critical_customer_flag": premise.critical_customer_flag} if premise else None)
        if want_all or "meter" in sections:
            out["meter"] = ({"meter_id": meter.meter_id, "meter_number": meter.meter_number,
                             "size_inches": meter.size_inches, "meter_type": meter.meter_type,
                             "uom": meter.uom, "multiplier": meter.multiplier,
                             "amr_enabled": meter.amr_enabled, "status": meter.status} if meter else None)
        rate_class = self.config.rate_classes.get(account.rate_class_id)
        if want_all or "rate_class" in sections:
            out["rate_class"] = ({"rate_class_id": rate_class.rate_class_id, "name": rate_class.name,
                                  "effective_date": rate_class.effective_date,
                                  "fixed_charge": rate_class.fixed_charge} if rate_class else None)
        if want_all or "balance" in sections:
            total_due = self._total_due(account.account_id)
            past_due = self._past_due(account.account_id, today)
            oldest = self._oldest_past_due(account.account_id, today)
            days_past_due = (date.fromisoformat(today) - date.fromisoformat(oldest)).days if oldest else 0
            reasons = self._protective_reasons(account, today)
            out["balance"] = {"current_charges": round(total_due - past_due, 2), "past_due": past_due,
                              "unapplied_credit": self._credit_pool(account.account_id),
                              "total_due": total_due, "due_date": oldest or self._next_bill_due(account),
                              "days_past_due": max(days_past_due, 0),
                              "aging": self._aging(account.account_id, today)}
            out["delinquency"] = {"stage": account.delinquency_stage,
                                  "shutoff_eligible": bool(past_due >= self.config.profile.minimum_arrearage_for_notice
                                                           and not reasons),
                                  "protective_reasons": reasons}
        last_bill = self.config.bills.get(account.last_bill_id) if account.last_bill_id else None
        if want_all or "bill" in sections:
            out["last_bill"] = ({"bill_id": last_bill.bill_id, "bill_date": last_bill.bill_date,
                                 "total_due": last_bill.total_due, "status": last_bill.status}
                                if last_bill else None)
        payments = sorted([p for p in self.config.payments.values() if p.account_id == account.account_id],
                          key=lambda p: (p.payment_date, p.payment_id))
        if want_all or "payment" in sections:
            last = payments[-1] if payments else None
            out["last_payment_id"] = last.payment_id if last else None
        if want_all or "reads" in sections:
            reads = sorted([r for r in self.config.reads.values() if r.account_id == account.account_id],
                           key=lambda r: (r.read_date, r.read_id))[-12:]
            out["recent_reads"] = [{"read_id": r.read_id, "read_date": r.read_date,
                                    "read_source": r.read_source, "read_type": r.read_type,
                                    "prior_reading": r.prior_reading, "current_reading": r.current_reading,
                                    "usage": r.usage, "uom": r.uom, "status": r.status} for r in reads]
        if want_all or "transactions" in sections:
            txs = sorted([t for t in self.config.transactions.values() if t.account_id == account.account_id],
                         key=lambda t: (t.posting_date, t.transaction_id))[-25:]
            out["recent_transactions"] = [{"transaction_id": t.transaction_id, "ft_type": t.ft_type,
                                           "amount": t.amount, "posting_date": t.posting_date,
                                           "status": t.status, "open_amount": t.open_amount,
                                           "bill_id": t.reference.bill_id} for t in txs]
        return out

    def _next_bill_due(self, account: Account) -> Optional[str]:
        charges = self._open_charges(account.account_id)
        dues = [t.due_date for t in charges if t.due_date]
        return min(dues) if dues else None

    @tool
    def get_account(self, account_id: Optional[str] = None, include: Optional[List[str]] = None) -> dict:
        """Full read-back of an account: parties, premise, meter, tariff, balance and links.

        Args:
            account_id: Account to read.
            include: Optional sections: customer, premise, meter, rate_class, balance, bill,
                payment (returns last_payment_id for lookup with get_payment), reads,
                transactions, all.

        Returns:
            Dictionary with the account aggregate.
        """
        account = self.config.accounts.get(account_id or "")
        if account is None:
            return self._err("ACCOUNT_NOT_FOUND", f"No account with id {account_id}.", account_id=account_id)
        return self._account_view(account, include)

    @tool
    def get_payment(self, payment_id: str) -> dict:
        """Read one payment record by id, including its allocations and notice effect.

        Args:
            payment_id: Payment to read, e.g. PMT-7000123448.

        Returns:
            Dictionary with the payment record (payment_id, account_id, payment_date, amount,
            method, status) or a refusal when the id is unknown.
        """
        if payment_id is None or not isinstance(payment_id, str) or not payment_id:
            return self._err("PAYMENT_NOT_FOUND", f"No payment with id {payment_id}.", payment_id=payment_id)
        payment = self.config.payments.get(payment_id)
        if payment is None:
            return self._err("PAYMENT_NOT_FOUND", f"No payment with id {payment_id}.", payment_id=payment_id)
        return payment.model_dump()

    @tool
    def list_payments(self, payment_id: Optional[str] = None, account_id: Optional[str] = None,
                      method: Optional[str] = None, channel: Optional[str] = None,
                      status: Optional[str] = None, return_code: Optional[str] = None,
                      payment_date_from: Optional[str] = None, payment_date_to: Optional[str] = None,
                      confirmation_number: Optional[str] = None, page: int = 1,
                      page_size: int = 25) -> dict:
        """Search payments across all accounts by id, method, channel, status or date.

        Args:
            payment_id: Exact payment id filter, e.g. PMT-7000123470.
            account_id: Exact account id filter.
            method: payment_method enum filter, e.g. ACH, CHECK, CASH.
            channel: payment_channel enum filter, e.g. AUTOPAY, ONLINE, COUNTER, MAIL.
            status: payment_status enum filter, e.g. SETTLED, RETURNED, REVERSED.
            return_code: Bank return code filter, e.g. R01.
            payment_date_from: Earliest payment date (ISO date, inclusive).
            payment_date_to: Latest payment date (ISO date, inclusive).
            confirmation_number: Exact confirmation number filter.
            page: Page number, 1-based.
            page_size: Results per page.

        Returns:
            Paged dictionary of matching payment_id rows, ordered by payment_date then
            payment_id, with page, page_size, total and has_more. Each row carries only the
            payment_id; read the full payment record (account_id, amount, dates, method,
            channel, check/masked/confirmation fields, status, applications, unapplied_amount,
            cancelled_notice_id, return fields, created_at) with get_payment(payment_id).
        """
        for label, value in (("payment_id", payment_id), ("account_id", account_id),
                             ("method", method), ("channel", channel), ("status", status),
                             ("return_code", return_code),
                             ("confirmation_number", confirmation_number)):
            if value is not None and not isinstance(value, str):
                return self._err("VALIDATION_ERROR", f"{label} must be a string.", **{label: value})
        try:
            date_from = date.fromisoformat(payment_date_from) if payment_date_from else None
            date_to = date.fromisoformat(payment_date_to) if payment_date_to else None
        except (ValueError, TypeError):
            return self._err("VALIDATION_ERROR",
                             "payment_date_from and payment_date_to must be ISO dates.",
                             payment_date_from=payment_date_from, payment_date_to=payment_date_to)
        if date_from and date_to and date_to < date_from:
            return self._err("VALIDATION_ERROR", "payment_date_to must not precede payment_date_from.",
                             payment_date_from=payment_date_from, payment_date_to=payment_date_to)
        if (isinstance(page, bool) or not isinstance(page, int)
                or isinstance(page_size, bool) or not isinstance(page_size, int)
                or page < 1 or page_size < 1 or page_size > 200):
            return self._err("INVALID_PAGE", "page must be >= 1 and page_size between 1 and 200.",
                             page=page, page_size=page_size)
        rows = []
        for payment in sorted(self.config.payments.values(),
                              key=lambda p: (p.payment_date, p.payment_id)):
            if payment_id and payment.payment_id != payment_id:
                continue
            if account_id and payment.account_id != account_id:
                continue
            if method and payment.method != method:
                continue
            if channel and payment.channel != channel:
                continue
            if status and payment.status != status:
                continue
            if return_code and (payment.return_code or "") != return_code:
                continue
            if confirmation_number and payment.confirmation_number != confirmation_number:
                continue
            if date_from and payment.payment_date < date_from.isoformat():
                continue
            if date_to and payment.payment_date > date_to.isoformat():
                continue
            rows.append({"payment_id": payment.payment_id})
        total = len(rows)
        start = (page - 1) * page_size
        return {"payments": rows[start:start + page_size], "page": page, "page_size": page_size,
                "total": total, "has_more": start + page_size < total}

    def _cycle_of_account(self, account_id: str) -> Optional[int]:
        """Private helper: the read/bill cycle of the account that owns a read."""
        account = self.config.accounts.get(account_id or "")
        return account.billing_cycle if account is not None else None

    @tool
    def list_meter_reads(self, account_id: Optional[str] = None, read_status: Optional[str] = None,
                         read_source: Optional[str] = None, read_type: Optional[str] = None,
                         meter_id: Optional[str] = None, read_date_from: Optional[str] = None,
                         read_date_to: Optional[str] = None, billing_cycle: Optional[int] = None,
                         page: int = 1, page_size: int = 25) -> dict:
        """Enumerate meter reads across accounts by status, cycle, source, type or date range.

        Args:
            account_id: Filter to one account's reads.
            read_status: read_status enum, e.g. PENDING_REVIEW, VALIDATED, BILLED.
            read_source: read_source enum, e.g. AMI, FIELD, ESTIMATE.
            read_type: read_type enum, e.g. ACTUAL, ESTIMATED, FINAL.
            meter_id: Filter to one meter's reads.
            read_date_from: Earliest read date (ISO date, inclusive).
            read_date_to: Latest read date (ISO date, inclusive).
            billing_cycle: Filter to reads whose account is on this read/bill cycle.
            page: Page number, 1-based.
            page_size: Results per page.

        Returns:
            Paged dictionary of matching reads with count, total and has_more.
        """
        for label, value in (("account_id", account_id), ("read_status", read_status),
                             ("read_source", read_source), ("read_type", read_type),
                             ("meter_id", meter_id)):
            if value is not None and not isinstance(value, str):
                return self._err("VALIDATION_ERROR", f"{label} must be a string.", **{label: value})
        if read_status is not None and read_status not in REFERENCE_TABLES["read_status"]:
            return self._err("VALIDATION_ERROR", f"Unknown read_status '{read_status}'.",
                             read_status=read_status, allowed=REFERENCE_TABLES["read_status"])
        if read_source is not None and read_source not in REFERENCE_TABLES["read_source"]:
            return self._err("VALIDATION_ERROR", f"Unknown read_source '{read_source}'.",
                             read_source=read_source, allowed=REFERENCE_TABLES["read_source"])
        if read_type is not None and read_type not in REFERENCE_TABLES["read_type"]:
            return self._err("VALIDATION_ERROR", f"Unknown read_type '{read_type}'.",
                             read_type=read_type, allowed=REFERENCE_TABLES["read_type"])
        if billing_cycle is not None and (isinstance(billing_cycle, bool)
                                          or not isinstance(billing_cycle, int)
                                          or not (1 <= billing_cycle <= self.config.profile.billing_cycle_count)):
            return self._err("VALIDATION_ERROR",
                             f"billing_cycle must be an integer between 1 and "
                             f"{self.config.profile.billing_cycle_count}.",
                             billing_cycle=billing_cycle)
        try:
            date_from = date.fromisoformat(read_date_from) if read_date_from else None
            date_to = date.fromisoformat(read_date_to) if read_date_to else None
        except (ValueError, TypeError):
            return self._err("VALIDATION_ERROR", "read_date_from and read_date_to must be ISO dates.",
                             read_date_from=read_date_from, read_date_to=read_date_to)
        if date_from and date_to and date_to < date_from:
            return self._err("VALIDATION_ERROR", "read_date_to must not precede read_date_from.",
                             read_date_from=read_date_from, read_date_to=read_date_to)
        if page < 1 or page_size < 1 or page_size > 200:
            return self._err("INVALID_PAGE", "page must be >= 1 and page_size between 1 and 200.",
                             page=page, page_size=page_size)
        rows = []
        for read in sorted(self.config.reads.values(), key=lambda r: (r.read_date, r.read_id)):
            if account_id and read.account_id != account_id:
                continue
            if read_status and read.status != read_status:
                continue
            if read_source and read.read_source != read_source:
                continue
            if read_type and read.read_type != read_type:
                continue
            if meter_id and read.meter_id != meter_id:
                continue
            if date_from and read.read_date < date_from.isoformat():
                continue
            if date_to and read.read_date > date_to.isoformat():
                continue
            if billing_cycle is not None and self._cycle_of_account(read.account_id) != billing_cycle:
                continue
            rows.append({"read_id": read.read_id, "account_id": read.account_id,
                         "premise_id": read.premise_id, "meter_id": read.meter_id,
                         "read_date": read.read_date, "read_source": read.read_source,
                         "read_type": read.read_type, "prior_reading": read.prior_reading,
                         "current_reading": read.current_reading, "usage": read.usage,
                         "uom": read.uom, "status": read.status,
                         "validation": read.validation.model_dump(),
                         "service_order_id": read.service_order_id,
                         "estimated_of_read_id": read.estimated_of_read_id})
        total = len(rows)
        start = (page - 1) * page_size
        page_rows = rows[start:start + page_size]
        return {"reads": page_rows, "count": len(page_rows), "total": total,
                "page": page, "page_size": page_size,
                "has_more": start + page_size < total}

    @tool
    def create_account(self, customer_id: Optional[str] = None, premise_id: Optional[str] = None,
                       rate_class_id: Optional[str] = None, account_type: Optional[str] = None,
                       start_date: Optional[str] = None, landlord_agreement: bool = False,
                       autopay: Optional[dict] = None, budget_billing: Optional[dict] = None,
                       deposit_waived: bool = False) -> dict:
        """Open service for a customer at a premise and assess or waive the deposit.

        Args:
            customer_id: Billing party.
            premise_id: Service location.
            rate_class_id: Tariff to assign.
            account_type: account_type enum.
            start_date: Service start date.
            landlord_agreement: Owner liable for tenant usage.
            autopay: {enabled, method, masked_account, day}.
            budget_billing: {enrolled, levelized_amount}.
            deposit_waived: Waive the assessed deposit.

        Returns:
            Dictionary with the created account summary.
        """
        customer = self.config.customers.get(customer_id or "")
        if customer is None:
            return self._err("CUSTOMER_NOT_FOUND", f"No customer with id {customer_id}.",
                             customer_id=customer_id)
        premise = self.config.premises.get(premise_id or "")
        if premise is None:
            return self._err("PREMISE_NOT_FOUND", f"No premise with id {premise_id}.", premise_id=premise_id)
        rate_class = self.config.rate_classes.get(rate_class_id or "")
        if rate_class is None or rate_class.status != "ACTIVE":
            return self._err("RATE_CLASS_INELIGIBLE", f"Rate class {rate_class_id} is not an active tariff.",
                             rate_class_id=rate_class_id)
        if account_type not in REFERENCE_TABLES["account_type"]:
            return self._err("VALIDATION_ERROR", f"Unknown account_type '{account_type}'.",
                             account_type=account_type, allowed=REFERENCE_TABLES["account_type"])
        if rate_class.customer_class != account_type:
            return self._err("RATE_CLASS_INELIGIBLE",
                             f"Rate class {rate_class_id} serves {rate_class.customer_class}, not {account_type}.",
                             rate_class_id=rate_class_id, customer_class=rate_class.customer_class,
                             account_type=account_type)
        for existing in sorted(self.config.accounts.values(), key=lambda a: a.account_id):
            if existing.premise_id == premise.premise_id and existing.service_status in ("PENDING", "ACTIVE", "SUSPENDED"):
                return self._err("PREMISE_ALREADY_BILLED",
                                 f"Premise {premise.premise_id} already has active account {existing.account_id}.",
                                 premise_id=premise.premise_id, active_account_id=existing.account_id)
        try:
            start = start_date or self._today()
            date.fromisoformat(start)
        except (ValueError, TypeError):
            return self._err("VALIDATION_ERROR", f"start_date '{start_date}' is not an ISO date.",
                             start_date=start_date)
        profile = self.config.profile
        history = []
        for bill in sorted(self.config.bills.values(), key=lambda b: b.bill_date):
            account = self.config.accounts.get(bill.account_id)
            if account is not None and account.premise_id == premise.premise_id and bill.status == "FINAL":
                history.append(bill.total_due)
        if history:
            average_bill = round(sum(history[-12:]) / len(history[-12:]), 2)
        else:
            first_rate = rate_class.tiers[0].rate_per_unit if rate_class.tiers else 0.0
            average_bill = round(rate_class.fixed_charge + profile.estimated_charge_for_unread * first_rate, 2)
        if customer.customer_type in ("RESIDENTIAL", "RESIDENTIAL_LOW_INCOME", "MULTI_FAMILY_MASTER"):
            multiplier = rate_class.deposit_multiplier_override or profile.deposit_residential_multiplier
            deposit = round(average_bill * multiplier, 2)
        else:
            deposit = round(average_bill * profile.deposit_commercial_months, 2)
        if deposit_waived or landlord_agreement:
            deposit = 0.0
        autopay_settings = AutopaySettings()
        if autopay is not None:
            if not isinstance(autopay, dict):
                return self._err("VALIDATION_ERROR",
                                 "autopay must be an object {enabled, method, masked_account, day}.",
                                 autopay=autopay)
            try:
                autopay_settings = AutopaySettings(**autopay)
            except ValidationError as exc:
                return self._err("VALIDATION_ERROR", "autopay was rejected.", problem=str(exc), autopay=autopay)
        if budget_billing is not None:
            if not isinstance(budget_billing, dict):
                return self._err("VALIDATION_ERROR",
                                 "budget_billing must be an object {enrolled, levelized_amount}.",
                                 budget_billing=budget_billing)
            levelized_given = budget_billing.get("levelized_amount")
            if levelized_given is not None and (isinstance(levelized_given, bool)
                                               or not isinstance(levelized_given, (int, float))):
                return self._err("VALIDATION_ERROR", "budget_billing.levelized_amount must be a number.",
                                 levelized_amount=levelized_given)
        account_id = self._alloc("account", "", 10, self.config.accounts)
        account = Account(
            account_id=account_id, customer_id=customer.customer_id, premise_id=premise.premise_id,
            rate_class_id=rate_class.rate_class_id, account_type=account_type, service_status="PENDING",
            landlord_agreement=landlord_agreement, start_date=start, stop_date=None,
            billing_cycle=premise.billing_cycle, deposit_required=deposit > 0, deposit_held=deposit,
            deposit_interest_accrued=0.0,
            autopay=autopay_settings, paperless=False, tax_exempt=False,
            mailing_address=None, notes=None, last_bill_id=None, last_bill_date=None,
            next_read_date=self._next_read_date(premise.billing_cycle), refund_due_date=None,
            delinquency_stage="CURRENT", created_at=self.config.current_time,
            updated_at=self.config.current_time,
            budget_billing=BudgetBilling(enrolled=False, levelized_amount=None, enrolled_date=None,
                                         trueup_month=profile.budget_billing_trueup_month),
        )
        if budget_billing and budget_billing.get("enrolled"):
            account.budget_billing = BudgetBilling(
                enrolled=True,
                levelized_amount=round(sum(history[-12:]) / len(history[-12:]), 2) if history else average_bill,
                enrolled_date=self._today(), trueup_month=profile.budget_billing_trueup_month)
        self.config.accounts[account_id] = account
        deposit_tx_id = None
        if deposit > 0:
            tx_id = self._alloc("transaction", "FT-", 8, self.config.transactions)
            self.config.transactions[tx_id] = FinancialTransaction(
                transaction_id=tx_id, account_id=account_id, ft_type="DEPOSIT", amount=deposit,
                currency=profile.currency, posting_date=self._today(), effective_date=self._today(),
                status="POSTED", open_amount=0.0, aging_bucket="CURRENT",
                reference=TransactionReference(), description="Security deposit assessed at opening",
                created_by="desk_operator")
            deposit_tx_id = tx_id
        return {"account_id": account_id, "customer_id": customer.customer_id,
                "premise_id": premise.premise_id, "rate_class_id": rate_class.rate_class_id,
                "account_type": account_type, "service_status": account.service_status,
                "start_date": account.start_date, "billing_cycle": account.billing_cycle,
                "deposit_required": account.deposit_required, "deposit_held": account.deposit_held,
                "deposit_transaction_id": deposit_tx_id, "next_read_date": account.next_read_date,
                "created_at": account.created_at}

    @tool
    def update_account(self, account_id: Optional[str] = None, rate_class_id: Optional[str] = None,
                       mailing_address: Optional[dict] = None, autopay: Optional[dict] = None,
                       budget_billing: Optional[dict] = None, paperless: Optional[bool] = None,
                       language_preference: Optional[str] = None, landlord_agreement: Optional[bool] = None,
                       tax_exempt: Optional[bool] = None, notes: Optional[str] = None) -> dict:
        """Amend an account: tariff, mailing address, autopay, budget billing, flags and notes.

        Args:
            account_id: Account to amend.
            rate_class_id: New tariff, effective at the next bill date.
            mailing_address: Bill mailing override.
            autopay: {enabled, method, masked_account, day}.
            budget_billing: {enrolled, levelized_amount}.
            paperless: Suppress printed bill.
            language_preference: EN or ES (recorded on the customer).
            landlord_agreement: Owner liable for tenant usage.
            tax_exempt: Municipal tax exemption.
            notes: Operator notes.

        Returns:
            Dictionary with the updated account fields.
        """
        account = self.config.accounts.get(account_id or "")
        if account is None:
            return self._err("ACCOUNT_NOT_FOUND", f"No account with id {account_id}.", account_id=account_id)
        if account.service_status == "CLOSED":
            return self._err("ACCOUNT_CLOSED", f"Account {account_id} is CLOSED and cannot be amended.",
                             account_id=account_id)
        if language_preference is not None and language_preference not in ("EN", "ES"):
            return self._err("VALIDATION_ERROR", "language_preference must be EN or ES.",
                             language_preference=language_preference)
        if budget_billing is not None:
            if not isinstance(budget_billing, dict):
                return self._err("VALIDATION_ERROR",
                                 "budget_billing must be an object {enrolled, levelized_amount}.",
                                 budget_billing=budget_billing)
            levelized_given = budget_billing.get("levelized_amount")
            if levelized_given is not None and (isinstance(levelized_given, bool)
                                               or not isinstance(levelized_given, (int, float))):
                return self._err("VALIDATION_ERROR", "budget_billing.levelized_amount must be a number.",
                                 levelized_amount=levelized_given)
        if mailing_address is not None and not isinstance(mailing_address, dict):
            return self._err("VALIDATION_ERROR", "mailing_address must be an object.",
                             mailing_address=mailing_address)
        if autopay is not None and not isinstance(autopay, dict):
            return self._err("VALIDATION_ERROR", "autopay must be an object.", autopay=autopay)
        new_address = None
        if mailing_address is not None:
            try:
                new_address = PostalAddress(**mailing_address)
            except ValidationError as exc:
                return self._err("VALIDATION_ERROR", "mailing_address was rejected.", problem=str(exc),
                                 mailing_address=mailing_address)
        new_autopay = None
        if autopay is not None:
            try:
                new_autopay = AutopaySettings(**autopay)
            except ValidationError as exc:
                return self._err("VALIDATION_ERROR", "autopay was rejected.", problem=str(exc), autopay=autopay)
        rate_class_effective = None
        if rate_class_id is not None:
            rate_class = self.config.rate_classes.get(rate_class_id)
            if rate_class is None or rate_class.status != "ACTIVE" or rate_class.customer_class != account.account_type:
                return self._err("RATE_CLASS_INELIGIBLE",
                                 f"Rate class {rate_class_id} is not eligible for account type {account.account_type}.",
                                 rate_class_id=rate_class_id, account_type=account.account_type)
            rate_class_effective = account.last_bill_date or self._today()
        if budget_billing is not None and budget_billing.get("enrolled"):
            plan = self.config.plans.get(account.active_plan_id) if account.active_plan_id else None
            if plan is not None and plan.status == "ACTIVE" and plan.plan_type in ("INSTALLMENT_ARREARS", "DEFERRED_PAYMENT", "MEDICAL_PLAN"):
                return self._err("PLAN_ACTIVE_CONFLICT",
                                 f"Budget billing cannot be enrolled while installment plan {plan.plan_id} is active.",
                                 account_id=account_id, active_plan_id=plan.plan_id)
        if rate_class_id is not None:
            account.rate_class_id = rate_class_id
        if new_address is not None:
            account.mailing_address = new_address
        if new_autopay is not None:
            account.autopay = new_autopay
        if budget_billing is not None:
            enrolled = bool(budget_billing.get("enrolled", False))
            levelized = budget_billing.get("levelized_amount")
            if enrolled and levelized is None:
                bills = sorted([b for b in self.config.bills.values()
                                if b.account_id == account.account_id and b.status == "FINAL"],
                               key=lambda b: b.bill_date)[-12:]
                levelized = (round(sum(b.total_due for b in bills) / len(bills), 2) if bills else None)
            account.budget_billing = BudgetBilling(
                enrolled=enrolled, levelized_amount=levelized,
                enrolled_date=self._today() if enrolled else None,
                trueup_month=self.config.profile.budget_billing_trueup_month if enrolled else None)
        if paperless is not None:
            account.paperless = paperless
        if landlord_agreement is not None:
            account.landlord_agreement = landlord_agreement
        if tax_exempt is not None:
            account.tax_exempt = tax_exempt
        if notes is not None:
            account.notes = notes
        if language_preference is not None:
            customer = self.config.customers.get(account.customer_id)
            if customer is not None:
                customer.language_preference = language_preference
        account.updated_at = self.config.current_time
        return {"account_id": account.account_id, "rate_class_id": account.rate_class_id,
                "rate_class_effective_date": rate_class_effective,
                "autopay": account.autopay.model_dump(),
                "budget_billing": account.budget_billing.model_dump(),
                "paperless": account.paperless, "language_preference": language_preference,
                "landlord_agreement": account.landlord_agreement, "tax_exempt": account.tax_exempt,
                "notes": account.notes, "updated_at": account.updated_at}

    @tool
    def close_account(self, account_id: Optional[str] = None, stop_date: Optional[str] = None,
                      close_reason: Optional[str] = None, final_read_id: Optional[str] = None,
                      forwarding_address: Optional[dict] = None, apply_deposit: bool = True) -> dict:
        """End service: final read, final bill, deposit applied, refund clock started.

        Args:
            account_id: Account to close.
            stop_date: Service end / move-out date.
            close_reason: Reason for closing.
            final_read_id: Validated final read to bill.
            forwarding_address: Address for the final bill and refund.
            apply_deposit: Apply the held deposit to the final bill.

        Returns:
            Dictionary with the closed account, final bill and refund details.
        """
        account = self.config.accounts.get(account_id or "")
        if account is None:
            return self._err("ACCOUNT_NOT_FOUND", f"No account with id {account_id}.", account_id=account_id)
        if account.service_status == "CLOSED":
            return self._err("ACCOUNT_ALREADY_CLOSED", f"Account {account_id} is already CLOSED.",
                             account_id=account_id)
        open_orders = [o for o in self.config.service_orders.values()
                       if o.account_id == account.account_id and o.status in OPEN_ORDER_STATUSES]
        if open_orders:
            order = sorted(open_orders, key=lambda o: o.service_order_id)[0]
            return self._err("OPEN_SERVICE_ORDER_EXISTS",
                             f"Service order {order.service_order_id} is still open on account {account.account_id}.",
                             account_id=account.account_id, service_order_id=order.service_order_id)
        try:
            stop = stop_date or self._today()
            date.fromisoformat(stop)
        except (ValueError, TypeError):
            return self._err("VALIDATION_ERROR", f"stop_date '{stop_date}' is not an ISO date.",
                             stop_date=stop_date)
        forwarding = None
        if forwarding_address is not None:
            if not isinstance(forwarding_address, dict):
                return self._err("VALIDATION_ERROR", "forwarding_address must be an object.",
                                 forwarding_address=forwarding_address)
            try:
                forwarding = PostalAddress(**forwarding_address)
            except ValidationError as exc:
                return self._err("VALIDATION_ERROR", "forwarding_address was rejected.", problem=str(exc),
                                 forwarding_address=forwarding_address)
        read: Optional[MeterRead] = None
        if final_read_id:
            read = self.config.reads.get(final_read_id)
            if read is None or read.status != "VALIDATED" or (read.account_id and read.account_id != account.account_id):
                return self._err("NO_VALID_FINAL_READ",
                                 f"Read {final_read_id} is not a validated, unbilled read for account {account.account_id}.",
                                 account_id=account.account_id, final_read_id=final_read_id)
        else:
            candidates = [r for r in self.config.reads.values()
                          if r.account_id == account.account_id and r.status == "VALIDATED"]
            if candidates:
                read = sorted(candidates, key=lambda r: (r.read_date, r.read_id))[-1]
        period_start = (account.last_bill_date or account.start_date)
        period_end = read.read_date if read is not None else stop
        if period_end < period_start:
            period_end = stop
        if read is None:
            read = self._estimate_read(account, period_end)
            if read is None:
                return self._err("NO_VALID_FINAL_READ",
                                 f"No validated read and no installed meter for account {account.account_id}.",
                                 account_id=account.account_id)
            read.status = "VALIDATED"
            read.read_type = "FINAL"
            read.read_source = "ESTIMATE"
            self.config.reads[read.read_id] = read
        else:
            read.read_type = "FINAL"
        bill = self._build_bill(account, "FINAL", period_start, period_end, read, dry_run=False)
        tx = self._post_bill(account, bill, read, take_credit=True)
        deposit_applied = 0.0
        if apply_deposit and account.deposit_held > 0:
            deposit_applied = round(account.deposit_held, 2)
            account.deposit_held = 0.0
            tx_id = self._alloc("transaction", "FT-", 8, self.config.transactions)
            self.config.transactions[tx_id] = FinancialTransaction(
                transaction_id=tx_id, account_id=account.account_id, ft_type="DEPOSIT_APPLIED",
                amount=-deposit_applied, currency=self.config.profile.currency,
                posting_date=self._today(), effective_date=self._today(), status="POSTED",
                open_amount=-deposit_applied, aging_bucket="CREDIT",
                reference=TransactionReference(bill_id=bill.bill_id),
                description="Security deposit applied to the final bill", created_by="desk_operator")
        suppressed_notice = None
        if account.open_notice_id:
            notice = self.config.notices.get(account.open_notice_id)
            if notice is not None and notice.status not in TERMINAL_NOTICE_STATUSES:
                notice.status = "SUPPRESSED"
                notice.cancellation_reason = "ACCOUNT_CLOSED"
                suppressed_notice = notice.notice_id
            account.open_notice_id = None
        self._cancel_pending_orders(account.account_id, "SHUT_OFF")
        total_due_after = self._total_due(account.account_id)
        credit_balance = round(-total_due_after, 2) if total_due_after < 0 else 0.0
        refund_due = None
        if credit_balance > 0:
            refund_due = (self._today_date() + timedelta(
                days=self.config.profile.final_bill_refund_days)).isoformat()
        account.refund_due_date = refund_due
        account.stop_date = stop
        if forwarding is not None:
            account.mailing_address = forwarding
        account.service_status = "CLOSED"
        account.delinquency_stage = self._compute_stage(account, self._today())
        account.notes = (account.notes or "") + (f" | close_reason={close_reason}" if close_reason else "")
        account.updated_at = self.config.current_time
        premise = self.config.premises.get(account.premise_id)
        if premise is not None:
            premise.service_status = "INACTIVE"
        return {"account_id": account.account_id, "service_status": account.service_status,
                "stop_date": account.stop_date, "final_bill_id": bill.bill_id,
                "final_bill_total_due": bill.total_due, "deposit_applied": deposit_applied,
                "credit_balance": credit_balance, "refund_due_date": refund_due,
                "suppressed_notice_id": suppressed_notice, "closed_at": self.config.current_time}

    # ------------------------------------------------------------------ reads and billing

    def _prepare_read(self, meter_id: Optional[str], premise_id: Optional[str], read_date: Optional[str],
                      current_reading: Optional[int], read_source: Optional[str], read_type: Optional[str],
                      service_order_id: Optional[str], note: Optional[str]) -> dict:
        """Validate a meter-read request without writing any state.

        Returns either the native error envelope or {"read": <field values>, "meta": <derived flags>}.
        """
        if meter_id is not None and not isinstance(meter_id, str):
            return self._err("VALIDATION_ERROR", "meter_id must be a string.", meter_id=meter_id)
        if premise_id is not None and not isinstance(premise_id, str):
            return self._err("VALIDATION_ERROR", "premise_id must be a string.", premise_id=premise_id)
        if service_order_id is not None and not isinstance(service_order_id, str):
            return self._err("VALIDATION_ERROR", "service_order_id must be a string.",
                             service_order_id=service_order_id)
        meter = self.config.meters.get(meter_id or "")
        if meter is None:
            return self._err("METER_NOT_FOUND", f"No meter with id {meter_id}.", meter_id=meter_id)
        if meter.status != "IN_SERVICE":
            return self._err("METER_NOT_IN_SERVICE",
                             f"Meter {meter.meter_id} is {meter.status} and cannot be read.",
                             meter_id=meter.meter_id, status=meter.status)
        if isinstance(current_reading, bool) or not isinstance(current_reading, int) or current_reading < 0:
            return self._err("VALIDATION_ERROR", "current_reading must be a non-negative integer.",
                             current_reading=current_reading)
        try:
            read_day = date.fromisoformat(read_date or self._today())
        except (ValueError, TypeError):
            return self._err("VALIDATION_ERROR", f"read_date '{read_date}' is not an ISO date.",
                             read_date=read_date)
        if read_day > self._today_date() + timedelta(days=1):
            return self._err("VALIDATION_ERROR", "read_date may not be later than tomorrow.",
                             read_date=read_day.isoformat(), today=self._today())
        if read_source not in REFERENCE_TABLES["read_source"]:
            return self._err("VALIDATION_ERROR", f"Unknown read_source '{read_source}'.",
                             read_source=read_source, allowed=REFERENCE_TABLES["read_source"])
        if read_type not in REFERENCE_TABLES["read_type"]:
            return self._err("VALIDATION_ERROR", f"Unknown read_type '{read_type}'.",
                             read_type=read_type, allowed=REFERENCE_TABLES["read_type"])
        for existing in self.config.reads.values():
            if (existing.meter_id == meter.meter_id and existing.read_date == read_day.isoformat()
                    and existing.status != "VOID"):
                return self._err("DUPLICATE_READ",
                                 f"A read already exists for meter {meter.meter_id} on {read_day.isoformat()}.",
                                 meter_id=meter.meter_id, read_date=read_day.isoformat(),
                                 read_id=existing.read_id)
        history = [r for r in self.config.reads.values() if r.meter_id == meter.meter_id and r.status != "VOID"]
        history.sort(key=lambda r: (r.read_date, r.read_id))
        prior_read = history[-1] if history else None
        prior = prior_read.current_reading if prior_read else 0
        rollover = False
        if current_reading < prior:
            if prior >= 900000 and current_reading < 100000:
                rollover = True
            else:
                return self._err("READ_OUT_OF_SEQUENCE",
                                 f"Reading {current_reading} is below the prior reading {prior} on meter {meter.meter_id}.",
                                 meter_id=meter.meter_id, prior_reading=prior, current_reading=current_reading,
                                 read_date=read_day.isoformat())
        raw = (1000000 - prior) + current_reading if rollover else current_reading - prior
        usage = int(raw) * int(meter.multiplier)
        if read_type == "ESTIMATED":
            trailing = [r for r in history if r.read_type == "ESTIMATED"]
            consecutive = 0
            for row in reversed(history):
                if row.read_type == "ESTIMATED":
                    consecutive += 1
                else:
                    break
            if consecutive >= self.config.profile.max_consecutive_estimated_reads:
                return self._err("ESTIMATE_LIMIT_REACHED",
                                 f"{consecutive} consecutive estimated reads already exist for meter {meter.meter_id}; "
                                 "an actual read is required.",
                                 meter_id=meter.meter_id, read_date=read_day.isoformat(),
                                 max_consecutive_estimated_reads=self.config.profile.max_consecutive_estimated_reads,
                                 existing_estimate_reads=trailing)
        actuals = [r.usage for r in history if r.read_type in ("ACTUAL", "CUSTOMER", "FINAL")]
        trailing_average = round(sum(actuals[-12:]) / len(actuals[-12:]), 2) if actuals else 0.0
        threshold = self.config.profile.high_read_review_percent / 100.0
        if len(actuals) >= 2 and trailing_average > 0 and usage > trailing_average * threshold:
            return self._err("HIGH_READ_REQUIRES_REVIEW",
                             f"Read of {usage} CCF on meter {meter.meter_id} is "
                             f"{round(usage / trailing_average * 100, 1)}% of the trailing average "
                             f"({trailing_average} CCF); billing is blocked until the read is released or replaced by a re-read.",
                             meter_id=meter.meter_id, premise_id=premise_id or meter.premise_id,
                             read_date=read_day.isoformat(), prior_reading=prior,
                             current_reading=current_reading, usage=usage, uom=meter.uom,
                             trailing_12_average_ccf=trailing_average,
                             threshold_percent=self.config.profile.high_read_review_percent,
                             suggested_action="request_service_order(order_type=\"METER_REREAD\")")
        served_premise_id = premise_id or meter.premise_id
        premise = self.config.premises.get(served_premise_id)
        account_id = ""
        closed_at_premise = False
        for account in sorted(self.config.accounts.values(), key=lambda a: a.account_id):
            if account.premise_id != served_premise_id:
                continue
            if account.service_status in ("PENDING", "ACTIVE", "SUSPENDED"):
                account_id = account.account_id
                break
            if account.service_status == "CLOSED":
                closed_at_premise = True
        if read_type != "FINAL":
            if premise is not None and premise.service_status == "INACTIVE":
                return self._err("PREMISE_SERVICE_INACTIVE",
                                 f"Premise {served_premise_id} service is INACTIVE; no read can be billed.",
                                 premise_id=served_premise_id)
            if not account_id and closed_at_premise:
                return self._err("ACCOUNT_CLOSED",
                                 f"The account at premise {served_premise_id} is CLOSED and cannot take new reads.",
                                 premise_id=served_premise_id)
        flags = ReadValidation(high_read=False, low_read=False, zero_use=usage == 0, rollover=rollover,
                               messages=[note] if isinstance(note, str) and note else [])
        return {
            "read": {
                "meter_id": meter.meter_id, "premise_id": served_premise_id, "account_id": account_id,
                "read_date": read_day.isoformat(), "read_source": read_source, "read_type": read_type,
                "prior_reading": prior, "current_reading": current_reading, "usage": usage,
                "uom": meter.uom, "multiplier": meter.multiplier, "validation": flags,
                "status": "VALIDATED", "service_order_id": service_order_id, "estimated_of_read_id": None,
                "created_at": self.config.current_time,
            },
            "meta": {"account_id": account_id, "zero_use": usage == 0,
                     "previous_zero": prior_read is not None and prior_read.validation.zero_use},
        }

    def _commit_read(self, prepared: dict) -> MeterRead:
        """Store a read accepted by _prepare_read, allocating its identifier."""
        read_id = self._alloc("read", "RD-", 10, self.config.reads)
        read = MeterRead(read_id=read_id, **prepared["read"])
        self.config.reads[read_id] = read
        return read

    @tool
    def record_meter_read(self, meter_id: Optional[str] = None, premise_id: Optional[str] = None,
                          read_date: Optional[str] = None, current_reading: Optional[int] = None,
                          read_source: Optional[str] = None, read_type: str = "ACTUAL",
                          service_order_id: Optional[str] = None, note: Optional[str] = None) -> dict:
        """Validate and accept a meter read so it can be rated.

        Args:
            meter_id: Meter being read.
            premise_id: Premise served.
            read_date: Date of the read.
            current_reading: Register value.
            read_source: read_source enum.
            read_type: read_type enum, default ACTUAL.
            service_order_id: Field order that produced the read.
            note: Free-text note.

        Returns:
            Dictionary with the stored read, or a refusal when validation fails.
        """
        prepared = self._prepare_read(meter_id, premise_id, read_date, current_reading, read_source,
                                      read_type, service_order_id, note)
        if not isinstance(prepared, dict) or "error" in prepared:
            return prepared
        read = self._commit_read(prepared)
        result = {"read_id": read.read_id, "meter_id": read.meter_id, "premise_id": read.premise_id,
                  "account_id": read.account_id, "read_date": read.read_date,
                  "read_source": read.read_source, "read_type": read.read_type,
                  "prior_reading": read.prior_reading, "current_reading": read.current_reading,
                  "usage": read.usage, "uom": read.uom, "multiplier": read.multiplier,
                  "validation": read.validation.model_dump(), "status": read.status,
                  "created_at": read.created_at}
        meta = prepared["meta"]
        if meta["zero_use"] and meta["previous_zero"] and meta["account_id"]:
            order_id = self._alloc("service_order", "SO-", 6, self.config.service_orders)
            account = self.config.accounts[meta["account_id"]]
            self.config.service_orders[order_id] = ServiceOrderRequest(
                service_order_id=order_id, account_id=meta["account_id"], premise_id=read.premise_id,
                meter_id=read.meter_id, order_type="LEAK_INVESTIGATION", priority="ROUTINE",
                reason="Two consecutive zero-use reads", requested_date=self._today(),
                scheduled_date=self._next_business_day(self._today_date()).isoformat(),
                status="REQUESTED", created_at=self.config.current_time)
            result["leak_investigation_order_id"] = order_id
            account.updated_at = self.config.current_time
        return result

    @tool
    def generate_bill(self, account_id: Optional[str] = None, bill_type: str = "REGULAR",
                      period_start: Optional[str] = None, period_end: Optional[str] = None,
                      read_id: Optional[str] = None, use_estimate: bool = False,
                      dry_run: bool = False) -> dict:
        """Rate a validated read against the account's tariff and post a FINAL bill.

        Args:
            account_id: Account to bill.
            bill_type: REGULAR, FINAL, OFF_CYCLE, REBILL or BUDGET_TRUEUP.
            period_start: Service period start.
            period_end: Service period end.
            read_id: Validated read to rate; omit to select the covering read.
            use_estimate: Bill from an estimate when no actual read exists.
            dry_run: Compute without posting.

        Returns:
            Dictionary with the produced bill and its ledger transaction.
        """
        account = self.config.accounts.get(account_id or "")
        if account is None:
            return self._err("ACCOUNT_NOT_FOUND", f"No account with id {account_id}.", account_id=account_id)
        if account.service_status == "CLOSED":
            return self._err("ACCOUNT_NOT_ACTIVE", f"Account {account_id} is CLOSED.", account_id=account_id)
        if bill_type not in ("REGULAR", "FINAL", "OFF_CYCLE", "REBILL", "BUDGET_TRUEUP"):
            return self._err("VALIDATION_ERROR", f"Unsupported bill_type '{bill_type}'.", bill_type=bill_type)
        try:
            start = date.fromisoformat(period_start or "")
            end = date.fromisoformat(period_end or "")
        except (ValueError, TypeError):
            return self._err("VALIDATION_ERROR",
                             "period_start and period_end must be ISO dates.",
                             period_start=period_start, period_end=period_end)
        if end < start:
            return self._err("VALIDATION_ERROR", "period_end must not precede period_start.",
                             period_start=start.isoformat(), period_end=end.isoformat())
        if end > self._today_date():
            return self._err("VALIDATION_ERROR", "period_end may not be in the future.",
                             period_end=end.isoformat(), today=self._today())
        for bill in self.config.bills.values():
            if bill.account_id != account.account_id or bill.status in ("VOID", "REBILLED"):
                continue
            if bill.bill_type not in ("REGULAR", "FINAL", "OFF_CYCLE", "BUDGET_TRUEUP"):
                continue
            if not (end < date.fromisoformat(bill.period_start) or start > date.fromisoformat(bill.period_end)):
                return self._err("BILL_PERIOD_OVERLAP",
                                 f"Period {start.isoformat()}..{end.isoformat()} overlaps bill {bill.bill_id} "
                                 f"({bill.period_start}..{bill.period_end}).",
                                 account_id=account.account_id, bill_id=bill.bill_id,
                                 period_start=start.isoformat(), period_end=end.isoformat())
        premise = self.config.premises.get(account.premise_id)
        meter = self.config.meters.get(premise.meter_id) if premise else None
        if meter is None or meter.status != "IN_SERVICE":
            return self._err("METER_NOT_IN_SERVICE",
                             f"No in-service meter on premise {account.premise_id}.",
                             account_id=account.account_id,
                             meter_id=meter.meter_id if meter else None,
                             meter_status=meter.status if meter else None)
        if read_id:
            candidate = self.config.reads.get(read_id)
            if candidate is not None and candidate.status == "BILLED":
                return self._err("READ_ALREADY_BILLED", f"Read {read_id} has already been billed.",
                                 account_id=account.account_id, read_id=read_id)
        read = self._select_read(account, start.isoformat(), end.isoformat(), read_id)
        if read is None and read_id:
            return self._err("NO_VALID_READ",
                             f"Read {read_id} is not a validated, unbilled read covering the period.",
                             account_id=account.account_id, read_id=read_id)
        estimated_from = None
        if read is None and use_estimate:
            recent = sorted([r for r in self.config.reads.values()
                             if r.meter_id == meter.meter_id and r.status != "VOID"],
                            key=lambda r: (r.read_date, r.read_id))
            consecutive = 0
            for row in reversed(recent):
                if row.read_type == "ESTIMATED":
                    consecutive += 1
                else:
                    break
            if consecutive >= self.config.profile.max_consecutive_estimated_reads:
                return self._err("ESTIMATE_LIMIT_REACHED",
                                 f"{consecutive} consecutive estimated reads already exist for meter {meter.meter_id}.",
                                 account_id=account.account_id, meter_id=meter.meter_id,
                                 max_consecutive_estimated_reads=self.config.profile.max_consecutive_estimated_reads)
            read = self._estimate_read(account, end.isoformat())
            estimated_from = recent[-1].read_id if recent else None
        if read is None:
            return self._err("NO_VALID_READ",
                             f"No validated read covers {start.isoformat()}..{end.isoformat()} for account {account.account_id}.",
                             account_id=account.account_id, period_start=start.isoformat(),
                             period_end=end.isoformat())
        if read.status == "BILLED":
            return self._err("READ_ALREADY_BILLED", f"Read {read.read_id} has already been billed.",
                             account_id=account.account_id, read_id=read.read_id)
        bill = self._build_bill(account, bill_type, start.isoformat(), end.isoformat(), read, dry_run)
        if dry_run:
            out = bill.model_dump()
            out["dry_run"] = True
            return out
        if estimated_from is not None:
            read.estimated_of_read_id = estimated_from
            self.config.reads[read.read_id] = read
        tx = self._post_bill(account, bill, read)
        out = bill.model_dump()
        out["service_period"] = {"start_date": bill.period_start, "end_date": bill.period_end,
                                 "days": bill.days}
        out["delinquency_stage"] = account.delinquency_stage
        out["ledger_transaction_id"] = tx.transaction_id
        return out

    @tool
    def get_bill(self, bill_id: Optional[str] = None, account_id: Optional[str] = None,
                 status: Optional[str] = None, include_charge_lines: bool = True) -> dict:
        """Read one bill, or list an account's bills by status.

        Args:
            bill_id: Bill to read.
            account_id: List this account's bills.
            status: Filter listed bills by DRAFT, FINAL, VOID or REBILLED.
            include_charge_lines: Include charge lines.

        Returns:
            Dictionary with the bill, or a list of the account's bills.
        """
        if bill_id:
            bill = self.config.bills.get(bill_id)
            if bill is None or (account_id and bill.account_id != account_id):
                return self._err("BILL_NOT_FOUND", f"No bill with id {bill_id}.", bill_id=bill_id)
            out = bill.model_dump()
            if not include_charge_lines:
                out.pop("charge_lines", None)
            return out
        if not account_id:
            return self._err("VALIDATION_ERROR", "Supply bill_id or account_id.", bill_id=bill_id,
                             account_id=account_id)
        if account_id not in self.config.accounts:
            return self._err("ACCOUNT_NOT_FOUND", f"No account with id {account_id}.", account_id=account_id)
        rows = []
        for bill in sorted(self.config.bills.values(), key=lambda b: (b.bill_date, b.bill_id)):
            if bill.account_id != account_id or (status and bill.status != status):
                continue
            row = bill.model_dump()
            if not include_charge_lines:
                row.pop("charge_lines", None)
            rows.append(row)
        return {"account_id": account_id, "bills": rows, "count": len(rows)}

    @tool
    def void_bill(self, bill_id: Optional[str] = None, reason_code: Optional[str] = None,
                  reason_note: Optional[str] = None, rebill: bool = False) -> dict:
        """Void a bill that has no payment applied, release its read and optionally rebill.

        Args:
            bill_id: Bill to void.
            reason_code: Reason for voiding.
            reason_note: Free-text note.
            rebill: Immediately regenerate a corrected bill.

        Returns:
            Dictionary with the voided bill, released read and the rebill link.
        """
        bill = self.config.bills.get(bill_id or "")
        if bill is None:
            return self._err("BILL_NOT_FOUND", f"No bill with id {bill_id}.", bill_id=bill_id)
        if bill.status in ("VOID", "REBILLED"):
            return self._err("BILL_ALREADY_VOID", f"Bill {bill.bill_id} is already {bill.status}.",
                             bill_id=bill.bill_id, status=bill.status)
        if bill.status != "FINAL":
            return self._err("BILL_NOT_VOIDABLE", f"Bill {bill.bill_id} is {bill.status} and cannot be voided.",
                             bill_id=bill.bill_id, status=bill.status)
        for payment in self.config.payments.values():
            if payment.account_id != bill.account_id or payment.status != "SETTLED":
                continue
            for application in payment.applications:
                if application.bill_id == bill.bill_id:
                    return self._err("PAYMENT_APPLIED_TO_BILL",
                                     f"Bill {bill.bill_id} has payment {payment.payment_id} applied and cannot be voided.",
                                     bill_id=bill.bill_id, payment_id=payment.payment_id)
        read = self.config.reads.get(bill.read.read_id) if bill.read.read_id else None
        reversal_id = None
        amount = round(bill.subtotal + bill.late_fee + bill.adjustments, 2)
        if bill.ledger_transaction_id:
            original = self.config.transactions.get(bill.ledger_transaction_id)
            reversal_id = self._alloc("transaction", "FT-", 8, self.config.transactions)
            self.config.transactions[reversal_id] = FinancialTransaction(
                transaction_id=reversal_id, account_id=bill.account_id, ft_type="BILL",
                amount=-amount, currency=self.config.profile.currency, posting_date=self._today(),
                effective_date=self._today(), status="POSTED", open_amount=0.0, aging_bucket="CREDIT",
                reference=TransactionReference(bill_id=bill.bill_id),
                description=f"Reversal of bill {bill.bill_id}", created_by="desk_operator")
            if original is not None:
                original.status = "REVERSED"
                original.reversed_by_transaction_id = reversal_id
                original.open_amount = 0.0
        released_read_id = None
        if read is not None and read.status == "BILLED":
            read.status = "VALIDATED"
            released_read_id = read.read_id
        bill.void_reason_code = reason_code
        bill.void_note = reason_note
        rebill_link = None
        account = self.config.accounts.get(bill.account_id)
        if rebill and account is not None and read is not None:
            corrected = self._build_bill(account, "REBILL", bill.period_start, bill.period_end, read, dry_run=False)
            corrected.rebill_of_bill_id = bill.bill_id
            self._post_bill(account, corrected, read)
            bill.status = "REBILLED"
            rebill_link = {"bill_id": corrected.bill_id, "rebill_of_bill_id": bill.bill_id,
                           "total_due": corrected.total_due}
        else:
            bill.status = "VOID"
        if account is not None and account.last_bill_id == bill.bill_id:
            account.updated_at = self.config.current_time
        return {"bill_id": bill.bill_id, "status": bill.status, "void_reason_code": bill.void_reason_code,
                "void_note": bill.void_note, "released_read_id": released_read_id,
                "reversal_transaction_id": reversal_id, "rebill": rebill_link}

    # ------------------------------------------------------------------ money

    @tool
    def record_payment(self, account_id: Optional[str] = None, amount: Optional[float] = None,
                       method: Optional[str] = None, channel: str = "COUNTER",
                       payment_date: Optional[str] = None, check_number: Optional[str] = None,
                       masked_account: Optional[str] = None, apply_to_bill_ids: Optional[List[str]] = None,
                       source: Optional[str] = None) -> dict:
        """Post tendered funds, allocate them to open charges and cancel a paid notice.

        Args:
            account_id: Credited account.
            amount: Tendered amount, greater than zero.
            method: payment_method enum.
            channel: COUNTER, MAIL, ONLINE, IVR, KIOSK, AUTOPAY or LOCKBOX.
            payment_date: Tender date.
            check_number: Check number.
            masked_account: Masked funding account.
            apply_to_bill_ids: Explicit bills to pay instead of oldest-first.
            source: Origin of the posting.

        Returns:
            Dictionary with the payment, its applications and the account effect.
        """
        account = self.config.accounts.get(account_id or "")
        if account is None:
            return self._err("ACCOUNT_NOT_FOUND", f"No account with id {account_id}.", account_id=account_id)
        if account.service_status == "CLOSED":
            return self._err("ACCOUNT_CLOSED", f"Account {account_id} is CLOSED and cannot take payments.",
                             account_id=account_id)
        if method not in REFERENCE_TABLES["payment_method"]:
            return self._err("INVALID_PAYMENT_METHOD", f"Unknown payment method '{method}'.",
                             method=method, allowed=REFERENCE_TABLES["payment_method"])
        if channel not in REFERENCE_TABLES["payment_channel"]:
            return self._err("VALIDATION_ERROR", f"Unknown channel '{channel}'.",
                             channel=channel, allowed=REFERENCE_TABLES["payment_channel"])
        if isinstance(amount, bool) or not isinstance(amount, (int, float)) or amount <= 0:
            return self._err("VALIDATION_ERROR", "amount must be a number greater than zero.", amount=amount)
        try:
            tender = date.fromisoformat(payment_date or self._today())
        except (ValueError, TypeError):
            return self._err("VALIDATION_ERROR", f"payment_date '{payment_date}' is not an ISO date.",
                             payment_date=payment_date)
        if apply_to_bill_ids is not None:
            open_by_bill = {}
            for tx in self._open_charges(account.account_id):
                if tx.reference.bill_id:
                    open_by_bill[tx.reference.bill_id] = round(
                        open_by_bill.get(tx.reference.bill_id, 0.0) + tx.open_amount, 2)
            for bill_id in apply_to_bill_ids:
                if bill_id not in self.config.bills:
                    return self._err("BILL_NOT_FOUND", f"No bill with id {bill_id}.", bill_id=bill_id)
                if self.config.bills[bill_id].account_id != account.account_id:
                    return self._err("VALIDATION_ERROR", f"Bill {bill_id} does not belong to account {account.account_id}.",
                                     bill_id=bill_id, account_id=account.account_id)
            open_total = round(sum(open_by_bill.get(b, 0.0) for b in apply_to_bill_ids), 2)
            if round(amount, 2) > open_total:
                return self._err("AMOUNT_EXCEEDS_OPEN_BALANCE",
                                 f"Amount {round(amount, 2):.2f} exceeds the open balance {open_total:.2f} of the specified bills.",
                                 account_id=account.account_id, amount=round(amount, 2), open_balance=open_total)
        previous_total_due = self._total_due(account.account_id)
        previous_past_due = self._past_due(account.account_id, self._today())
        allocation = self._apply_to_charges(account.account_id, round(amount, 2), apply_to_bill_ids)
        payment_id = self._alloc("payment", "PMT-", 10, self.config.payments)
        confirmation = f"CNF-{tender.strftime('%Y%m%d')}-{int(payment_id.split('-')[-1]) % 1000000:06d}"
        tx_id = self._alloc("transaction", "FT-", 8, self.config.transactions)
        payment = Payment(
            payment_id=payment_id, account_id=account.account_id, amount=round(amount, 2),
            payment_date=tender.isoformat(), posted_date=self._today(), method=method, channel=channel,
            check_number=check_number, masked_account=masked_account, confirmation_number=confirmation,
            status="SETTLED", applications=allocation["applications"],
            unapplied_amount=allocation["unapplied"], cancelled_notice_id=None,
            created_at=self.config.current_time,
        )
        self.config.payments[payment_id] = payment
        self.config.transactions[tx_id] = FinancialTransaction(
            transaction_id=tx_id, account_id=account.account_id, ft_type="PAYMENT",
            amount=-round(amount, 2), currency=self.config.profile.currency,
            posting_date=self._today(), effective_date=tender.isoformat(), status="POSTED",
            open_amount=-allocation["unapplied"],
            aging_bucket="CREDIT" if allocation["unapplied"] > 0 else "CURRENT",
            reference=TransactionReference(payment_id=payment_id),
            description=f"{method} payment - thank you" + (f" ({source})" if source else ""),
            created_by="desk_operator")
        cancelled_notice = None
        if self._total_due(account.account_id) <= 0.0 and account.open_notice_id:
            notice = self.config.notices.get(account.open_notice_id)
            if notice is not None and notice.status not in TERMINAL_NOTICE_STATUSES:
                notice.status = "PAID_IN_FULL"
                notice.cancellation_reason = "PAID_IN_FULL"
                cancelled_notice = notice.notice_id
                account.open_notice_id = None
                payment.cancelled_notice_id = cancelled_notice
                self._cancel_pending_orders(account.account_id, "SHUT_OFF")
        plan = self.config.plans.get(account.active_plan_id) if account.active_plan_id else None
        if plan is not None and plan.status == "ACTIVE":
            remaining = round(amount, 2)
            for installment in sorted(plan.installment_schedule, key=lambda i: i.number):
                if remaining < installment.amount or installment.status == "PAID":
                    continue
                if installment.due_date > tender.isoformat():
                    continue
                installment.status = "PAID"
                installment.paid_date = tender.isoformat()
                installment.payment_id = payment_id
                remaining = round(remaining - installment.amount, 2)
                plan.installments_paid += 1
            plan.missed_installments = 0
            pending = [i for i in plan.installment_schedule if i.status != "PAID"]
            plan.next_due_date = pending[0].due_date if pending else None
            if not pending:
                plan.status = "COMPLETED"
                account.active_plan_id = None
        account.delinquency_stage = self._compute_stage(account, self._today())
        account.updated_at = self.config.current_time
        return {"payment_id": payment.payment_id, "account_id": payment.account_id,
                "amount": payment.amount, "currency": self.config.profile.currency,
                "method": payment.method, "channel": payment.channel,
                "payment_date": payment.payment_date, "posted_date": payment.posted_date,
                "confirmation_number": payment.confirmation_number, "status": payment.status,
                "applications": [a.model_dump() for a in payment.applications],
                "unapplied_amount": payment.unapplied_amount,
                "account_effect": {"previous_total_due": previous_total_due,
                                   "new_total_due": self._total_due(account.account_id),
                                   "new_past_due": self._past_due(account.account_id, self._today()),
                                   "previous_past_due": previous_past_due,
                                   "delinquency_stage": account.delinquency_stage,
                                   "shutoff_notice_cancelled": cancelled_notice},
                "created_at": payment.created_at}

    @tool
    def reverse_payment(self, payment_id: Optional[str] = None, reason_code: Optional[str] = None,
                        return_code: Optional[str] = None, effective_date: Optional[str] = None,
                        reinstate_notice: bool = True) -> dict:
        """Reverse a returned or dishonoured payment and post the returned-payment fee.

        Args:
            payment_id: Payment to reverse.
            reason_code: Reason for the reversal.
            return_code: Bank return code, e.g. R01, R09.
            effective_date: Effective date of the reversal.
            reinstate_notice: Reinstate a notice the payment had cancelled.

        Returns:
            Dictionary with the reversed payment, restored balances and fee.
        """
        payment = self.config.payments.get(payment_id or "")
        if payment is None:
            return self._err("PAYMENT_NOT_FOUND", f"No payment with id {payment_id}.", payment_id=payment_id)
        if payment.status in ("REVERSED", "RETURNED"):
            return self._err("PAYMENT_ALREADY_REVERSED", f"Payment {payment.payment_id} has already been reversed.",
                             payment_id=payment.payment_id, status=payment.status)
        if payment.status != "SETTLED":
            return self._err("PAYMENT_NOT_REVERSIBLE",
                             f"Payment {payment.payment_id} is {payment.status} and cannot be reversed.",
                             payment_id=payment.payment_id, status=payment.status)
        try:
            effective = date.fromisoformat(effective_date or self._today())
        except (ValueError, TypeError):
            return self._err("VALIDATION_ERROR", f"effective_date '{effective_date}' is not an ISO date.",
                             effective_date=effective_date)
        restored = []
        for application in payment.applications:
            tx = self.config.transactions.get(application.transaction_id)
            if tx is not None:
                tx.open_amount = round(tx.open_amount + application.amount_applied, 2)
                restored.append({"bill_id": application.bill_id, "transaction_id": tx.transaction_id,
                                 "amount_restored": application.amount_applied})
        account = self.config.accounts.get(payment.account_id)
        payment.status = "RETURNED" if return_code else "REVERSED"
        payment.return_code = return_code
        payment.return_reason = {"R01": "Insufficient funds", "R09": "Uncollected funds",
                                 "R02": "Account closed"}.get(return_code or "", reason_code or "Payment reversed")
        payment.unapplied_amount = 0.0
        rev_id = self._alloc("transaction", "FT-", 8, self.config.transactions)
        self.config.transactions[rev_id] = FinancialTransaction(
            transaction_id=rev_id, account_id=payment.account_id, ft_type="RETURNED_PAYMENT",
            amount=payment.amount, currency=self.config.profile.currency, posting_date=self._today(),
            effective_date=effective.isoformat(), status="POSTED", open_amount=0.0,
            aging_bucket="CURRENT", reference=TransactionReference(payment_id=payment.payment_id),
            description=f"Reversal of payment {payment.payment_id}" + (f" ({return_code})" if return_code else ""),
            created_by="desk_operator")
        for ledger_entry in sorted(self.config.transactions.values(), key=lambda t: t.transaction_id):
            if (ledger_entry.reference.payment_id == payment.payment_id
                    and ledger_entry.ft_type == "PAYMENT" and ledger_entry.open_amount < 0):
                ledger_entry.open_amount = 0.0
                ledger_entry.status = "REVERSED"
                ledger_entry.reversed_by_transaction_id = rev_id
        fee = round(self.config.profile.returned_payment_fee, 2)
        fee_id = self._alloc("transaction", "FT-", 8, self.config.transactions)
        self.config.transactions[fee_id] = FinancialTransaction(
            transaction_id=fee_id, account_id=payment.account_id, ft_type="NSF_FEE", amount=fee,
            currency=self.config.profile.currency, posting_date=self._today(),
            effective_date=effective.isoformat(),
            due_date=(self._today_date() + timedelta(days=self.config.profile.bill_due_days)).isoformat(),
            status="POSTED", open_amount=fee, aging_bucket="CURRENT",
            reference=TransactionReference(payment_id=payment.payment_id),
            description="Returned payment fee", created_by="desk_operator")
        reinstated = None
        if reinstate_notice and payment.cancelled_notice_id and account is not None:
            notice = self.config.notices.get(payment.cancelled_notice_id)
            if notice is not None and notice.status in TERMINAL_NOTICE_STATUSES:
                notice.status = "ISSUED"
                notice.service_order_id = None
                notice.cancellation_reason = None
                notice.served_date = None
                notice.cutoff_date = self._lawful_on_or_after(
                    date.fromisoformat(notice.issue_date)
                    + timedelta(days=self.config.profile.notice_days_before_termination)).isoformat()
                notice.hearing_rights_deadline = (
                    date.fromisoformat(notice.cutoff_date) - timedelta(days=3)).isoformat()
                account.open_notice_id = notice.notice_id
                reinstated = {"notice_id": notice.notice_id, "cutoff_date": notice.cutoff_date,
                              "status": notice.status}
        if account is not None:
            account.delinquency_stage = self._compute_stage(account, self._today())
            account.updated_at = self.config.current_time
            restored_total = self._total_due(account.account_id)
        else:
            restored_total = 0.0
        return {"payment_id": payment.payment_id, "status": payment.status,
                "return_code": payment.return_code, "return_reason": payment.return_reason,
                "reversed_applications": restored, "fee_transaction_id": fee_id, "fee_amount": fee,
                "restored_total_due": restored_total,
                "restored_delinquency_stage": account.delinquency_stage if account else None,
                "reinstated_notice": reinstated}

    @tool
    def create_adjustment(self, account_id: Optional[str] = None, adjustment_type: Optional[str] = None,
                          amount: Optional[float] = None, reason_code: Optional[str] = None,
                          reason_note: Optional[str] = None, effective_date: Optional[str] = None,
                          related_bill_id: Optional[str] = None,
                          related_service_order_id: Optional[str] = None,
                          approver_code: Optional[str] = None) -> dict:
        """Post a controlled credit or debit against an account.

        Args:
            account_id: Adjusted account.
            adjustment_type: CREDIT or DEBIT.
            amount: Positive magnitude.
            reason_code: adjustment_reason enum.
            reason_note: Free text shown on the ledger.
            effective_date: Effective date.
            related_bill_id: Bill the adjustment relates to.
            related_service_order_id: Field order evidencing a metering error.
            approver_code: Supervisor code required above the auto-approval limit.

        Returns:
            Dictionary with the posted adjustment and the new account balance.
        """
        account = self.config.accounts.get(account_id or "")
        if account is None:
            return self._err("ACCOUNT_NOT_FOUND", f"No account with id {account_id}.", account_id=account_id)
        if account.service_status == "CLOSED":
            return self._err("ACCOUNT_CLOSED",
                             f"Account {account.account_id} is CLOSED and cannot take new charges.",
                             account_id=account.account_id)
        if adjustment_type not in ("CREDIT", "DEBIT"):
            return self._err("VALIDATION_ERROR", "adjustment_type must be CREDIT or DEBIT.",
                             adjustment_type=adjustment_type)
        if reason_code not in REFERENCE_TABLES["adjustment_reason"]:
            return self._err("VALIDATION_ERROR", f"Unknown reason_code '{reason_code}'.",
                             reason_code=reason_code, allowed=REFERENCE_TABLES["adjustment_reason"])
        if isinstance(amount, bool) or not isinstance(amount, (int, float)) or amount <= 0:
            return self._err("VALIDATION_ERROR", "amount must be a number greater than zero.", amount=amount)
        if reason_code in REASON_NOTE_REQUIRED and not (reason_note or "").strip():
            return self._err("REASON_NOTE_REQUIRED", f"reason_note is required for {reason_code}.",
                             reason_code=reason_code)
        try:
            effective = date.fromisoformat(effective_date or self._today())
        except (ValueError, TypeError):
            return self._err("VALIDATION_ERROR", f"effective_date '{effective_date}' is not an ISO date.",
                             effective_date=effective_date)
        if related_bill_id and related_bill_id not in self.config.bills:
            return self._err("BILL_NOT_FOUND", f"No bill with id {related_bill_id}.", bill_id=related_bill_id)
        if related_bill_id and self.config.bills[related_bill_id].account_id != account.account_id:
            return self._err("VALIDATION_ERROR", f"Bill {related_bill_id} does not belong to account {account.account_id}.",
                             bill_id=related_bill_id, account_id=account.account_id)
        limit = self.config.profile.adjustment_auto_approval_limit
        if round(amount, 2) > limit:
            if not approver_code:
                return self._err("ADJUSTMENT_APPROVAL_REQUIRED",
                                 f"Adjustment of {round(amount, 2):.2f} exceeds the auto-approval limit {limit:.2f}; "
                                 "an approver_code is required.",
                                 amount=round(amount, 2), auto_approval_limit=limit)
            roster = {row["code"]: row for row in SUPERVISOR_ROSTER}
            approver = roster.get(approver_code)
            if approver is None:
                return self._err("INVALID_APPROVER", f"Approver code '{approver_code}' is not on the supervisor roster.",
                                 approver_code=approver_code, roster=sorted(roster.keys()))
            if float(approver["limit_usd"]) < round(amount, 2):
                return self._err("APPROVAL_LIMIT_EXCEEDED",
                                 f"Adjustment of {round(amount, 2):.2f} exceeds approver {approver_code} limit of "
                                 f"{float(approver['limit_usd']):.2f}.",
                                 amount=round(amount, 2), approver_code=approver_code,
                                 approver_limit_usd=float(approver["limit_usd"]))
        adjustment_id = self._alloc("adjustment", "ADJ-", 7, self.config.adjustments)
        signed = round(amount, 2) if adjustment_type == "DEBIT" else -round(amount, 2)
        tx_id = self._alloc("transaction", "FT-", 8, self.config.transactions)
        leftover = 0.0
        if adjustment_type == "CREDIT":
            allocation = self._apply_to_charges(account.account_id, round(amount, 2), None)
            leftover = allocation["unapplied"]
        adjustment = Adjustment(
            adjustment_id=adjustment_id, account_id=account.account_id, adjustment_type=adjustment_type,
            amount=round(amount, 2), reason_code=reason_code, reason_note=reason_note,
            effective_date=effective.isoformat(), related_bill_id=related_bill_id,
            related_service_order_id=related_service_order_id, approver_code=approver_code,
            status="POSTED", ledger_transaction_id=tx_id, created_at=self.config.current_time)
        self.config.adjustments[adjustment_id] = adjustment
        self.config.transactions[tx_id] = FinancialTransaction(
            transaction_id=tx_id, account_id=account.account_id, ft_type="ADJUSTMENT", amount=signed,
            currency=self.config.profile.currency, posting_date=self._today(),
            effective_date=effective.isoformat(),
            due_date=None if adjustment_type == "CREDIT" else (
                self._today_date() + timedelta(days=self.config.profile.bill_due_days)).isoformat(),
            status="POSTED",
            open_amount=(signed if adjustment_type == "DEBIT" else -leftover),
            aging_bucket="CREDIT" if adjustment_type == "CREDIT" else "CURRENT",
            reference=TransactionReference(adjustment_id=adjustment_id, bill_id=related_bill_id,
                                           service_order_id=related_service_order_id),
            description=f"{reason_code}: {reason_note or ''}".strip(), created_by="desk_operator")
        account.delinquency_stage = self._compute_stage(account, self._today())
        account.updated_at = self.config.current_time
        return {"adjustment_id": adjustment.adjustment_id, "account_id": adjustment.account_id,
                "adjustment_type": adjustment.adjustment_type, "amount": adjustment.amount,
                "reason_code": adjustment.reason_code, "reason_note": adjustment.reason_note,
                "effective_date": adjustment.effective_date,
                "related_bill_id": adjustment.related_bill_id, "approver_code": adjustment.approver_code,
                "status": adjustment.status, "ledger_transaction_id": tx_id,
                "new_total_due": self._total_due(account.account_id), "created_at": adjustment.created_at}

    @tool
    def list_account_transactions(self, account_id: Optional[str] = None, from_date: Optional[str] = None,
                                  to_date: Optional[str] = None, ft_type: Optional[str] = None,
                                  status: Optional[str] = None, include_reversed: bool = False,
                                  page: int = 1, page_size: int = 25) -> dict:
        """Page through an account's ledger with aging buckets and period totals.

        Args:
            account_id: Account whose ledger is listed.
            from_date: Range start.
            to_date: Range end.
            ft_type: transaction_type filter.
            status: POSTED, REVERSED or PENDING filter.
            include_reversed: Include reversed entries.
            page: Page number, 1-based.
            page_size: Results per page.

        Returns:
            Paged dictionary of ledger entries with totals.
        """
        account = self.config.accounts.get(account_id or "")
        if account is None:
            return self._err("ACCOUNT_NOT_FOUND", f"No account with id {account_id}.", account_id=account_id)
        if page < 1 or page_size < 1 or page_size > 200:
            return self._err("INVALID_PAGE", "page must be >= 1 and page_size between 1 and 200.",
                             page=page, page_size=page_size)
        try:
            start = date.fromisoformat(from_date) if from_date else None
            end = date.fromisoformat(to_date) if to_date else None
        except ValueError:
            return self._err("INVALID_DATE_RANGE", "from_date and to_date must be ISO dates.",
                             from_date=from_date, to_date=to_date)
        if start and end and end < start:
            return self._err("INVALID_DATE_RANGE", "to_date must not precede from_date.",
                             from_date=from_date, to_date=to_date)
        rows = []
        for tx in self.config.transactions.values():
            if tx.account_id != account.account_id:
                continue
            day = date.fromisoformat(tx.posting_date)
            if start and day < start:
                continue
            if end and day > end:
                continue
            if ft_type and tx.ft_type != ft_type:
                continue
            if status and tx.status != status:
                continue
            if not include_reversed and tx.status == "REVERSED":
                continue
            rows.append(tx)
        rows.sort(key=lambda t: (t.posting_date, t.transaction_id), reverse=True)
        totals = {"charges": 0.0, "payments": 0.0, "adjustments": 0.0, "late_fees": 0.0}
        for tx in rows:
            if tx.ft_type == "BILL":
                totals["charges"] = round(totals["charges"] + tx.amount, 2)
            elif tx.ft_type == "PAYMENT":
                totals["payments"] = round(totals["payments"] + tx.amount, 2)
            elif tx.ft_type == "ADJUSTMENT":
                totals["adjustments"] = round(totals["adjustments"] + tx.amount, 2)
            elif tx.ft_type == "LATE_FEE":
                totals["late_fees"] = round(totals["late_fees"] + tx.amount, 2)
        total = len(rows)
        start_index = (page - 1) * page_size
        page_rows = rows[start_index:start_index + page_size]
        return {"account_id": account.account_id, "as_of_date": self._today(),
                "currency": self.config.profile.currency,
                "transactions": [{"transaction_id": t.transaction_id, "ft_type": t.ft_type,
                                  "bill_id": t.reference.bill_id, "payment_id": t.reference.payment_id,
                                  "adjustment_id": t.reference.adjustment_id,
                                  "description": t.description, "amount": t.amount,
                                  "posting_date": t.posting_date, "due_date": t.due_date,
                                  "status": t.status, "aging_bucket": self._aging_bucket(t, self._today()),
                                  "open_amount": t.open_amount} for t in page_rows],
                "totals": totals, "page": page, "page_size": page_size, "total": total,
                "has_more": start_index + page_size < total}

    # ------------------------------------------------------------------ delinquency

    @tool
    def get_account_balance(self, account_id: Optional[str] = None, as_of_date: Optional[str] = None) -> dict:
        """Derived delinquency view: balance, aging, stage, protections and next cutoff.

        Args:
            account_id: Account to evaluate.
            as_of_date: Evaluation date; defaults to today.

        Returns:
            Dictionary with the balance, delinquency stage and shutoff eligibility.
        """
        account = self.config.accounts.get(account_id or "")
        if account is None:
            return self._err("ACCOUNT_NOT_FOUND", f"No account with id {account_id}.", account_id=account_id)
        try:
            as_of = (date.fromisoformat(as_of_date) if as_of_date else self._today_date()).isoformat()
        except (ValueError, TypeError):
            return self._err("VALIDATION_ERROR", f"as_of_date '{as_of_date}' is not an ISO date.",
                             as_of_date=as_of_date)
        total_due = self._total_due(account.account_id)
        past_due = self._past_due(account.account_id, as_of)
        oldest = self._oldest_past_due(account.account_id, as_of)
        days_past_due = (date.fromisoformat(as_of) - date.fromisoformat(oldest)).days if oldest else 0
        reasons = self._protective_reasons(account, as_of)
        late_fees = [t for t in self.config.transactions.values()
                     if t.account_id == account.account_id and t.ft_type == "LATE_FEE"]
        late_fees.sort(key=lambda t: (t.posting_date, t.transaction_id))
        last_fee = late_fees[-1] if late_fees else None
        return {"account_id": account.account_id, "as_of_date": as_of,
                "customer_id": account.customer_id, "service_status": account.service_status,
                "current_charges": round(total_due - past_due, 2), "past_due": past_due,
                "unapplied_credit": self._credit_pool(account.account_id), "total_due": total_due,
                "due_date": oldest or self._next_bill_due(account), "days_past_due": max(days_past_due, 0),
                "aging": self._aging(account.account_id, as_of),
                "delinquency_stage": account.delinquency_stage,
                "late_fee_last_assessed": ({"date": last_fee.posting_date, "amount": last_fee.amount}
                                           if last_fee else None),
                "deposit_held": account.deposit_held,
                "shutoff_eligible": bool(
                    past_due >= self.config.profile.minimum_arrearage_for_notice
                    and not reasons and account.service_status == "ACTIVE"),
                "protective_reasons": reasons,
                "next_lawful_cutoff_date": self._earliest_lawful_notice_date(account, as_of),
                "open_notice_id": account.open_notice_id, "active_hold_ids": list(account.active_hold_ids),
                "active_plan_id": account.active_plan_id}

    @tool
    def assess_late_fees(self, billing_cycle: Optional[int] = None,
                         account_ids: Optional[List[str]] = None, as_of_date: Optional[str] = None,
                         dry_run: bool = False) -> dict:
        """Run the penalty assessment over a billing cycle or explicit accounts.

        Args:
            billing_cycle: Cycle to run.
            account_ids: Explicit accounts to run instead of a cycle.
            as_of_date: Assessment date; defaults to today.
            dry_run: Compute without posting.

        Returns:
            Dictionary with assessed accounts, the total and skipped accounts.
        """
        profile = self.config.profile
        if billing_cycle is not None and not (1 <= billing_cycle <= profile.billing_cycle_count):
            return self._err("INVALID_CYCLE",
                             f"Billing cycle {billing_cycle} is out of range 1-{profile.billing_cycle_count}.",
                             billing_cycle=billing_cycle)
        try:
            as_of = (date.fromisoformat(as_of_date) if as_of_date else self._today_date()).isoformat()
        except (ValueError, TypeError):
            return self._err("VALIDATION_ERROR", f"as_of_date '{as_of_date}' is not an ISO date.",
                             as_of_date=as_of_date)
        if account_ids is not None:
            for account_id in account_ids:
                if account_id not in self.config.accounts:
                    return self._err("ACCOUNT_NOT_FOUND", f"No account with id {account_id}.",
                                     account_id=account_id)
        assessed = []
        skipped = []
        total = 0.0
        for account in sorted(self.config.accounts.values(), key=lambda a: a.account_id):
            if billing_cycle is not None and account.billing_cycle != billing_cycle:
                continue
            if account_ids is not None and account.account_id not in account_ids:
                continue
            if account.service_status == "CLOSED":
                skipped.append({"account_id": account.account_id, "reason": "ACCOUNT_CLOSED"})
                continue
            holds = self._active_holds(account.account_id, as_of)
            blocking = [h.hold_type for h in holds if h.hold_type in ("BANKRUPTCY", "DISPUTE")]
            if blocking:
                skipped.append({"account_id": account.account_id,
                                "reason": f"{sorted(blocking)[0]}_HOLD_ACTIVE"})
                continue
            past_due = self._past_due(account.account_id, as_of)
            if past_due <= 0:
                skipped.append({"account_id": account.account_id, "reason": "NOT_DELINQUENT"})
                continue
            oldest = self._oldest_past_due(account.account_id, as_of)
            days = (date.fromisoformat(as_of) - date.fromisoformat(oldest)).days if oldest else 0
            if days <= profile.late_fee_grace_days:
                skipped.append({"account_id": account.account_id, "reason": "WITHIN_GRACE_PERIOD"})
                continue
            already = any(t.account_id == account.account_id and t.ft_type == "LATE_FEE"
                          and t.posting_date == as_of for t in self.config.transactions.values())
            if already:
                skipped.append({"account_id": account.account_id, "reason": "ALREADY_ASSESSED"})
                continue
            fee = round(max(profile.late_fee_minimum, past_due * profile.late_fee_rate_percent / 100.0), 2)
            total = round(total + fee, 2)
            entry = {"account_id": account.account_id, "delinquent_balance": past_due, "late_fee": fee,
                     "penalty_bill_id": None, "ledger_transaction_id": None,
                     "delinquency_stage": account.delinquency_stage}
            if not dry_run:
                bill_id = self._alloc("bill", "BL-", 10, self.config.bills)
                tx_id = self._alloc("transaction", "FT-", 8, self.config.transactions)
                bill = Bill(
                    bill_id=bill_id, account_id=account.account_id, bill_type="PENALTY", status="FINAL",
                    bill_date=as_of,
                    due_date=(date.fromisoformat(as_of) + timedelta(days=profile.bill_due_days)).isoformat(),
                    period_start=as_of, period_end=as_of, days=0,
                    read=BillRead(read_id=None, read_date=None, read_type="ADJUSTED",
                                  read_source="ESTIMATE", usage=0, uom=profile.uom_default, estimated=False),
                    rate_class_id=account.rate_class_id,
                    charge_lines=[ChargeLine(line_number=1, charge_code="LATE_FEE",
                                             description=f"Late payment charge ({profile.late_fee_rate_percent}%)",
                                             quantity=1.0, unit="ACCOUNT", rate=fee, amount=fee)],
                    usage_total=0, usage_uom=profile.uom_default, subtotal=fee, total_due=fee,
                    amount_due_now=fee, currency=profile.currency, ledger_transaction_id=tx_id,
                    created_at=self.config.current_time)
                self.config.bills[bill_id] = bill
                self.config.transactions[tx_id] = FinancialTransaction(
                    transaction_id=tx_id, account_id=account.account_id, ft_type="LATE_FEE", amount=fee,
                    currency=profile.currency, posting_date=as_of, effective_date=as_of,
                    due_date=bill.due_date, status="POSTED", open_amount=fee, aging_bucket="CURRENT",
                    reference=TransactionReference(bill_id=bill_id),
                    description=f"Late payment charge ({profile.late_fee_rate_percent}%)",
                    created_by="desk_operator")
                account.last_bill_id = bill_id
                account.last_bill_date = as_of
                account.delinquency_stage = self._compute_stage(account, as_of)
                account.updated_at = self.config.current_time
                entry["penalty_bill_id"] = bill_id
                entry["ledger_transaction_id"] = tx_id
                entry["delinquency_stage"] = account.delinquency_stage
            assessed.append(entry)
        return {"as_of_date": as_of, "dry_run": dry_run, "assessed": assessed,
                "total_assessed": total, "skipped": skipped}

    @tool
    def issue_shutoff_notice(self, account_id: Optional[str] = None, notice_type: str = "TEN_DAY",
                             delivery_method: str = "FIRST_CLASS_MAIL", amount_due: Optional[float] = None,
                             hearing_rights: bool = True, override_reason: Optional[str] = None) -> dict:
        """Issue the regulated termination notice after the protection gate.

        Args:
            account_id: Account to notice.
            notice_type: notice_type enum, default TEN_DAY.
            delivery_method: FIRST_CLASS_MAIL, CERTIFIED_MAIL, PERSONAL_SERVICE or POSTED.
            amount_due: Arrearage the notice demands; defaults to the live total due.
            hearing_rights: State the right to contest.
            override_reason: Operator justification recorded on the notice.

        Returns:
            Dictionary with the issued notice and its lawful cutoff date.
        """
        account = self.config.accounts.get(account_id or "")
        if account is None:
            return self._err("ACCOUNT_NOT_FOUND", f"No account with id {account_id}.", account_id=account_id)
        if account.service_status not in ("ACTIVE", "SUSPENDED"):
            return self._err("ACCOUNT_NOT_ACTIVE",
                             f"Account {account.account_id} is {account.service_status}.",
                             account_id=account.account_id, service_status=account.service_status)
        if notice_type not in REFERENCE_TABLES["notice_type"]:
            return self._err("VALIDATION_ERROR", f"Unknown notice_type '{notice_type}'.",
                             notice_type=notice_type, allowed=REFERENCE_TABLES["notice_type"])
        if delivery_method not in REFERENCE_TABLES["notice_delivery_method"]:
            return self._err("VALIDATION_ERROR", f"Unknown delivery_method '{delivery_method}'.",
                             delivery_method=delivery_method,
                             allowed=REFERENCE_TABLES["notice_delivery_method"])
        if account.open_notice_id:
            open_notice = self.config.notices.get(account.open_notice_id)
            if open_notice is not None and open_notice.status not in TERMINAL_NOTICE_STATUSES:
                return self._err("NOTICE_ALREADY_OPEN",
                                 f"Account {account.account_id} already has open notice {open_notice.notice_id}.",
                                 account_id=account.account_id, notice_id=open_notice.notice_id)
        today = self._today()
        total_due = self._total_due(account.account_id)
        if amount_due is not None and (isinstance(amount_due, bool) or not isinstance(amount_due, (int, float))):
            return self._err("VALIDATION_ERROR", "amount_due must be a number.", amount_due=amount_due)
        demanded = round(amount_due, 2) if amount_due is not None else total_due
        reasons = self._protective_reasons(account, today)
        if reasons:
            return self._err("ACCOUNT_PROTECTED",
                             f"A {notice_type} notice cannot be issued for account {account.account_id}: "
                             f"{reasons[0]['type']} protects service.",
                             account_id=account.account_id, amount_due=demanded,
                             protective_reasons=reasons,
                             earliest_lawful_notice_date=self._earliest_lawful_notice_date(account, today),
                             regulatory_reference=self.config.profile.regulatory_reference)
        if demanded < self.config.profile.minimum_arrearage_for_notice:
            return self._err("ARREARAGE_BELOW_MINIMUM",
                             f"Arrearage {demanded:.2f} is below the minimum "
                             f"{self.config.profile.minimum_arrearage_for_notice:.2f} required for a notice.",
                             account_id=account.account_id, amount_due=demanded,
                             minimum_arrearage_for_notice=self.config.profile.minimum_arrearage_for_notice)
        issue = self._today_date()
        cutoff = self._lawful_on_or_after(issue + timedelta(days=self.config.profile.notice_days_before_termination))
        notice_id = self._alloc_notice_id(issue.year)
        served = delivery_method in ("PERSONAL_SERVICE", "POSTED")
        notice = ShutoffNotice(
            notice_id=notice_id, account_id=account.account_id, notice_type=notice_type,
            issue_date=issue.isoformat(), delivery_method=delivery_method,
            served_date=issue.isoformat() if served else None, amount_due_at_issue=demanded,
            cutoff_date=cutoff.isoformat(),
            hearing_rights_deadline=(cutoff - timedelta(days=3)).isoformat() if hearing_rights else None,
            status="SERVED" if served else "ISSUED",
            protection_check=ProtectionCheck(checked_at=self.config.current_time, protected=False, reasons=[]),
            service_order_id=None, cancellation_reason=None, override_reason=override_reason,
            regulatory_citation=self.config.profile.regulatory_reference)
        self.config.notices[notice_id] = notice
        account.open_notice_id = notice_id
        account.delinquency_stage = "NOTICE_ISSUED"
        account.updated_at = self.config.current_time
        return {"notice_id": notice.notice_id, "account_id": notice.account_id,
                "notice_type": notice.notice_type, "issue_date": notice.issue_date,
                "delivery_method": notice.delivery_method, "served_date": notice.served_date,
                "amount_due_at_issue": notice.amount_due_at_issue, "cutoff_date": notice.cutoff_date,
                "hearing_rights_deadline": notice.hearing_rights_deadline, "status": notice.status,
                "protection_check": notice.protection_check.model_dump(),
                "regulatory_citation": notice.regulatory_citation,
                "delinquency_stage": account.delinquency_stage}

    @tool
    def cancel_shutoff_notice(self, notice_id: Optional[str] = None, cancellation_reason: Optional[str] = None,
                              cancel_date: Optional[str] = None, note: Optional[str] = None) -> dict:
        """Cancel an open notice and its pending shutoff order.

        Args:
            notice_id: Notice to cancel.
            cancellation_reason: Reason, e.g. PAID_IN_FULL, PLAN_ENROLLED, PROTECTED_ACCOUNT, ERROR.
            cancel_date: Cancellation date; defaults to today.
            note: Free-text note.

        Returns:
            Dictionary with the cancelled notice and the account's new state.
        """
        notice = self.config.notices.get(notice_id or "")
        if notice is None:
            return self._err("NOTICE_NOT_FOUND", f"No notice with id {notice_id}.", notice_id=notice_id)
        if notice.status in TERMINAL_NOTICE_STATUSES:
            return self._err("NOTICE_ALREADY_CLOSED", f"Notice {notice.notice_id} is already {notice.status}.",
                             notice_id=notice.notice_id, status=notice.status)
        if cancellation_reason not in CANCELLATION_REASONS:
            return self._err("INVALID_CANCELLATION_REASON",
                             f"Cancellation reason '{cancellation_reason}' is not recognised.",
                             cancellation_reason=cancellation_reason, allowed=list(CANCELLATION_REASONS))
        try:
            when = date.fromisoformat(cancel_date or self._today())
        except (ValueError, TypeError):
            return self._err("VALIDATION_ERROR", f"cancel_date '{cancel_date}' is not an ISO date.",
                             cancel_date=cancel_date)
        notice.status = "CANCELLED"
        notice.cancellation_reason = cancellation_reason
        cancelled_orders = self._cancel_pending_orders(notice.account_id, "SHUT_OFF")
        account = self.config.accounts.get(notice.account_id)
        if account is not None:
            if account.open_notice_id == notice.notice_id:
                account.open_notice_id = None
            account.delinquency_stage = self._compute_stage(account, self._today())
            account.updated_at = self.config.current_time
        return {"notice_id": notice.notice_id, "account_id": notice.account_id, "status": notice.status,
                "cancellation_reason": notice.cancellation_reason, "cancel_date": when.isoformat(),
                "note": note, "cancelled_service_order_ids": cancelled_orders,
                "account_open_notice_id": account.open_notice_id if account else None,
                "delinquency_stage": account.delinquency_stage if account else None}

    @tool
    def place_hardship_hold(self, account_id: Optional[str] = None, hold_type: Optional[str] = None,
                            reason: Optional[str] = None, certifying_provider: Optional[dict] = None,
                            certification_date: Optional[str] = None, duration_days: Optional[int] = None,
                            documentation_ref: Optional[str] = None, notice_id: Optional[str] = None) -> dict:
        """Record a protection that suppresses an open notice and blocks issuance.

        Args:
            account_id: Protected account.
            hold_type: hold_type enum.
            reason: Required reason.
            certifying_provider: {name, license_number, npi, phone}; required for medical holds.
            certification_date: Date of certification.
            duration_days: Protection days; defaults to medical_protection_days.
            documentation_ref: Scanned certification reference.
            notice_id: Open notice this hold suppresses.

        Returns:
            Dictionary with the hold, the suppressed notice and the earliest notice date.
        """
        account = self.config.accounts.get(account_id or "")
        if account is None:
            return self._err("ACCOUNT_NOT_FOUND", f"No account with id {account_id}.", account_id=account_id)
        if hold_type not in REFERENCE_TABLES["hold_type"]:
            return self._err("INVALID_HOLD_TYPE", f"Unknown hold_type '{hold_type}'.",
                             hold_type=hold_type, allowed=REFERENCE_TABLES["hold_type"])
        if not (reason or "").strip():
            return self._err("VALIDATION_ERROR", "reason is required.", account_id=account.account_id)
        provider = None
        if hold_type == "MEDICAL_CERTIFICATION":
            if not isinstance(certifying_provider, dict):
                return self._err("PROVIDER_LICENCE_REQUIRED",
                                 "A medical certification hold requires certifying_provider as an object "
                                 "{name, license_number, npi, phone}.",
                                 account_id=account.account_id, hold_type=hold_type,
                                 certifying_provider=certifying_provider)
            if not (certifying_provider.get("license_number") or "").strip():
                return self._err("PROVIDER_LICENCE_REQUIRED",
                                 "A medical certification hold requires certifying_provider.license_number.",
                                 account_id=account.account_id, hold_type=hold_type)
            if not (certifying_provider.get("name") or "").strip():
                return self._err("PROVIDER_LICENCE_REQUIRED",
                                 "A medical certification hold requires certifying_provider.name.",
                                 account_id=account.account_id, hold_type=hold_type)
            try:
                provider = CertifyingProvider(**certifying_provider)
            except ValidationError as exc:
                return self._err("PROVIDER_LICENCE_REQUIRED", "certifying_provider was rejected.",
                                 problem=str(exc), certifying_provider=certifying_provider)
        for existing in self.config.holds.values():
            if (existing.account_id == account.account_id and existing.hold_type == hold_type
                    and existing.status == "ACTIVE"):
                return self._err("HOLD_ALREADY_ACTIVE",
                                 f"An active {hold_type} hold ({existing.hold_id}) already protects account {account.account_id}.",
                                 account_id=account.account_id, hold_id=existing.hold_id, hold_type=hold_type)
        try:
            cert = date.fromisoformat(certification_date or self._today())
        except (ValueError, TypeError):
            return self._err("VALIDATION_ERROR", f"certification_date '{certification_date}' is not an ISO date.",
                             certification_date=certification_date)
        try:
            days = int(duration_days) if duration_days is not None else self.config.profile.medical_protection_days
        except (TypeError, ValueError):
            return self._err("VALIDATION_ERROR", "duration_days must be an integer greater than zero.",
                             duration_days=duration_days)
        if days <= 0:
            return self._err("VALIDATION_ERROR", "duration_days must be greater than zero.", duration_days=days)
        used = 0
        if hold_type == "MEDICAL_CERTIFICATION":
            used = sum(h.cumulative_days_used for h in self.config.holds.values()
                       if h.account_id == account.account_id and h.hold_type == "MEDICAL_CERTIFICATION")
            if used + days > self.config.profile.medical_protection_max_days:
                return self._err("PROTECTION_CAP_REACHED",
                                 f"Medical protection of {days} days would take account {account.account_id} past the "
                                 f"{self.config.profile.medical_protection_max_days}-day cumulative cap (used {used}).",
                                 account_id=account.account_id, duration_days=days, days_used=used,
                                 medical_protection_max_days=self.config.profile.medical_protection_max_days)
        target_notice = None
        if notice_id:
            target_notice = self.config.notices.get(notice_id)
            if target_notice is None:
                return self._err("NOTICE_NOT_FOUND", f"No notice with id {notice_id}.", notice_id=notice_id)
            if target_notice.account_id != account.account_id:
                return self._err("NOTICE_NOT_FOUND", f"Notice {notice_id} does not belong to account {account.account_id}.",
                                 notice_id=notice_id, account_id=account.account_id)
        elif account.open_notice_id:
            target_notice = self.config.notices.get(account.open_notice_id)
        hold_id = self._alloc("hold", "HLD-", 6, self.config.holds)
        start = cert
        expiry = start + timedelta(days=days)
        hold = HardshipHold(
            hold_id=hold_id, account_id=account.account_id, hold_type=hold_type, reason=reason,
            certifying_provider=provider, certification_date=cert.isoformat(), start_date=start.isoformat(),
            expiry_date=expiry.isoformat(), cumulative_days_used=used + days if hold_type == "MEDICAL_CERTIFICATION" else 0,
            documentation_ref=documentation_ref, status="ACTIVE", release_reason=None,
            related_notice_id=target_notice.notice_id if target_notice else None)
        self.config.holds[hold_id] = hold
        if hold_id not in account.active_hold_ids:
            account.active_hold_ids.append(hold_id)
        suppressed = None
        if target_notice is not None and target_notice.status not in TERMINAL_NOTICE_STATUSES:
            target_notice.status = "SUPPRESSED"
            target_notice.cancellation_reason = "PROTECTED_ACCOUNT"
            suppressed = target_notice.status
            if account.open_notice_id == target_notice.notice_id:
                account.open_notice_id = None
            self._cancel_pending_orders(account.account_id, "SHUT_OFF")
        account.delinquency_stage = self._compute_stage(account, self._today())
        account.updated_at = self.config.current_time
        return {"hold_id": hold.hold_id, "account_id": hold.account_id, "hold_type": hold.hold_type,
                "reason": hold.reason,
                "certifying_provider": provider.model_dump() if provider else None,
                "certification_date": hold.certification_date, "start_date": hold.start_date,
                "expiry_date": hold.expiry_date, "cumulative_days_used": hold.cumulative_days_used,
                "status": hold.status, "related_notice_id": hold.related_notice_id,
                "suppressed_notice_status": suppressed,
                "earliest_lawful_notice_date": self._earliest_lawful_notice_date(account, self._today())}

    @tool
    def release_hardship_hold(self, hold_id: Optional[str] = None, release_reason: Optional[str] = None,
                              release_date: Optional[str] = None) -> dict:
        """End a protection early or record its expiry.

        Args:
            hold_id: Hold to end.
            release_reason: Reason the hold ended.
            release_date: Release date; defaults to today.

        Returns:
            Dictionary with the released hold and the earliest lawful notice date.
        """
        hold = self.config.holds.get(hold_id or "")
        if hold is None:
            return self._err("HOLD_NOT_FOUND", f"No hold with id {hold_id}.", hold_id=hold_id)
        if hold.status != "ACTIVE":
            return self._err("HOLD_ALREADY_RELEASED", f"Hold {hold.hold_id} is already {hold.status}.",
                             hold_id=hold.hold_id, status=hold.status)
        try:
            when = date.fromisoformat(release_date or self._today())
        except (ValueError, TypeError):
            return self._err("VALIDATION_ERROR", f"release_date '{release_date}' is not an ISO date.",
                             release_date=release_date)
        hold.status = "EXPIRED" if when.isoformat() >= hold.expiry_date else "RELEASED"
        hold.release_reason = release_reason
        account = self.config.accounts.get(hold.account_id)
        if account is not None:
            account.active_hold_ids = [h for h in account.active_hold_ids if h != hold.hold_id]
            account.delinquency_stage = self._compute_stage(account, self._today())
            account.updated_at = self.config.current_time
        earliest = (self._lawful_on_or_after(when + timedelta(days=1)).isoformat()
                    if account is None else self._earliest_lawful_notice_date(account, when.isoformat()))
        return {"hold_id": hold.hold_id, "account_id": hold.account_id, "status": hold.status,
                "release_reason": hold.release_reason, "release_date": when.isoformat(),
                "cumulative_days_used": hold.cumulative_days_used,
                "earliest_lawful_notice_date": earliest}

    @tool
    def create_payment_plan(self, account_id: Optional[str] = None, plan_type: str = "INSTALLMENT_ARREARS",
                            arrearage_amount: Optional[float] = None, down_payment: Optional[float] = None,
                            installment_count: Optional[int] = None, frequency: str = "MONTHLY",
                            first_due_date: Optional[str] = None, notes: Optional[str] = None) -> dict:
        """Establish an amortisation agreement over arrears and cancel any open notice.

        Args:
            account_id: Enrolled account.
            plan_type: INSTALLMENT_ARREARS, DEFERRED_PAYMENT, BUDGET_BILLING or MEDICAL_PLAN.
            arrearage_amount: Debt to amortise.
            down_payment: Down payment amount.
            installment_count: Number of installments.
            frequency: MONTHLY, SEMI_MONTHLY or WEEKLY.
            first_due_date: Date of installment 1.
            notes: Operator notes.

        Returns:
            Dictionary with the plan and its generated schedule.
        """
        account = self.config.accounts.get(account_id or "")
        if account is None:
            return self._err("ACCOUNT_NOT_FOUND", f"No account with id {account_id}.", account_id=account_id)
        if account.service_status == "CLOSED":
            return self._err("ACCOUNT_NOT_ACTIVE", f"Account {account_id} is CLOSED.", account_id=account_id)
        if plan_type not in ("INSTALLMENT_ARREARS", "DEFERRED_PAYMENT", "BUDGET_BILLING", "MEDICAL_PLAN"):
            return self._err("VALIDATION_ERROR", f"Unknown plan_type '{plan_type}'.", plan_type=plan_type)
        if frequency not in ("MONTHLY", "SEMI_MONTHLY", "WEEKLY"):
            return self._err("VALIDATION_ERROR", f"Unknown frequency '{frequency}'.", frequency=frequency)
        existing = self.config.plans.get(account.active_plan_id) if account.active_plan_id else None
        if existing is not None and existing.status == "ACTIVE":
            return self._err("PLAN_ALREADY_ACTIVE", f"Account {account.account_id} already has active plan {existing.plan_id}.",
                             account_id=account.account_id, plan_id=existing.plan_id)
        if any(h.hold_type == "BANKRUPTCY" for h in self._active_holds(account.account_id, self._today())):
            return self._err("ACCOUNT_PROTECTED",
                             f"Account {account.account_id} is under a bankruptcy stay.",
                             account_id=account.account_id)
        if arrearage_amount is not None and (isinstance(arrearage_amount, bool)
                                             or not isinstance(arrearage_amount, (int, float))):
            return self._err("VALIDATION_ERROR", "arrearage_amount must be a number.",
                             arrearage_amount=arrearage_amount)
        if down_payment is not None and (isinstance(down_payment, bool) or not isinstance(down_payment, (int, float))):
            return self._err("VALIDATION_ERROR", "down_payment must be a number.", down_payment=down_payment)
        if installment_count is not None and (isinstance(installment_count, bool)
                                              or not isinstance(installment_count, int)):
            return self._err("VALIDATION_ERROR", "installment_count must be an integer.",
                             installment_count=installment_count)
        live_arrearage = self._total_due(account.account_id)
        arrearage = round(arrearage_amount, 2) if arrearage_amount is not None else live_arrearage
        if arrearage <= 0 or live_arrearage <= 0:
            return self._err("ARREARAGE_NOT_FOUND",
                             f"Account {account.account_id} has no arrearage to amortise.",
                             account_id=account.account_id, arrearage_amount=arrearage,
                             live_total_due=live_arrearage)
        if installment_count is None or installment_count < 1:
            return self._err("VALIDATION_ERROR", "installment_count must be at least 1.",
                             installment_count=installment_count)
        if installment_count > self.config.profile.plan_max_installments:
            return self._err("TERM_TOO_LONG",
                             f"installment_count {installment_count} exceeds the maximum "
                             f"{self.config.profile.plan_max_installments}.",
                             installment_count=installment_count,
                             plan_max_installments=self.config.profile.plan_max_installments)
        minimum_down = round(arrearage * self.config.profile.plan_min_down_payment_percent / 100.0, 2)
        down = round(down_payment or 0.0, 2)
        if down < minimum_down:
            return self._err("DOWN_PAYMENT_TOO_LOW",
                             f"Down payment {down:.2f} is below the required {minimum_down:.2f} "
                             f"({self.config.profile.plan_min_down_payment_percent}% of {arrearage:.2f}).",
                             account_id=account.account_id, down_payment=down, minimum_required=minimum_down)
        try:
            first_due = date.fromisoformat(first_due_date or (self._today_date() + timedelta(days=30)).isoformat())
        except (ValueError, TypeError):
            return self._err("VALIDATION_ERROR", f"first_due_date '{first_due_date}' is not an ISO date.",
                             first_due_date=first_due_date)
        remainder = round(arrearage - down, 2)
        base = round(remainder / installment_count, 2)
        schedule = []
        for number in range(1, installment_count + 1):
            amount = base if number < installment_count else round(remainder - base * (installment_count - 1), 2)
            if frequency == "MONTHLY":
                due = self._add_months(first_due, number - 1)
            elif frequency == "SEMI_MONTHLY":
                due = first_due + timedelta(days=15 * (number - 1))
            else:
                due = first_due + timedelta(days=7 * (number - 1))
            schedule.append(Installment(number=number, due_date=due.isoformat(), amount=amount,
                                        status="PENDING", paid_date=None, payment_id=None))
        plan_id = self._alloc("plan", "PLAN-", 6, self.config.plans)
        levelized = None
        if plan_type == "BUDGET_BILLING":
            bills = sorted([b for b in self.config.bills.values()
                            if b.account_id == account.account_id and b.status == "FINAL"],
                           key=lambda b: b.bill_date)[-12:]
            levelized = round(sum(b.total_due for b in bills) / len(bills), 2) if bills else None
        plan = PaymentPlan(
            plan_id=plan_id, account_id=account.account_id, plan_type=plan_type, status="ACTIVE",
            arrearage_amount=arrearage, down_payment=down, down_payment_paid_date=self._today(),
            installment_amount=base, installment_count=installment_count, installments_paid=0,
            frequency=frequency, first_due_date=first_due.isoformat(),
            next_due_date=first_due.isoformat(), missed_installments=0, default_date=None,
            installment_schedule=schedule, notes=notes, created_at=self.config.current_time)
        self.config.plans[plan_id] = plan
        account.active_plan_id = plan_id
        if plan_type == "BUDGET_BILLING":
            account.budget_billing = BudgetBilling(
                enrolled=True, levelized_amount=levelized, enrolled_date=self._today(),
                trueup_month=self.config.profile.budget_billing_trueup_month)
        cancelled_notice = None
        if account.open_notice_id:
            notice = self.config.notices.get(account.open_notice_id)
            if notice is not None and notice.status not in TERMINAL_NOTICE_STATUSES:
                notice.status = "CANCELLED"
                notice.cancellation_reason = "PLAN_ENROLLED"
                cancelled_notice = notice.notice_id
            account.open_notice_id = None
            self._cancel_pending_orders(account.account_id, "SHUT_OFF")
        account.delinquency_stage = self._compute_stage(account, self._today())
        account.updated_at = self.config.current_time
        out = plan.model_dump()
        out["shutoff_notice_cancelled"] = cancelled_notice
        out["delinquency_stage"] = account.delinquency_stage
        return out

    # ------------------------------------------------------------------ field hand-off

    @tool
    def request_service_order(self, account_id: Optional[str] = None, order_type: Optional[str] = None,
                              priority: str = "ROUTINE", requested_date: Optional[str] = None,
                              reason: Optional[str] = None, related_notice_id: Optional[str] = None,
                              related_bill_id: Optional[str] = None, notes: Optional[str] = None) -> dict:
        """Create an outbound work request for the field-services department.

        Args:
            account_id: Requesting account.
            order_type: service_order_type enum.
            priority: ROUTINE, URGENT or EMERGENCY.
            requested_date: Requested date; defaults to today.
            reason: Required reason.
            related_notice_id: Notice the order executes (required for SHUT_OFF).
            related_bill_id: Bill the order relates to.
            notes: Operator notes.

        Returns:
            Dictionary with the created work request and its scheduled date.
        """
        account = self.config.accounts.get(account_id or "")
        if account is None:
            return self._err("ACCOUNT_NOT_FOUND", f"No account with id {account_id}.", account_id=account_id)
        if order_type not in REFERENCE_TABLES["service_order_type"]:
            return self._err("INVALID_ORDER_TYPE", f"Unknown order_type '{order_type}'.",
                             order_type=order_type, allowed=REFERENCE_TABLES["service_order_type"])
        if priority not in ("ROUTINE", "URGENT", "EMERGENCY"):
            return self._err("VALIDATION_ERROR", f"Unknown priority '{priority}'.", priority=priority)
        if not (reason or "").strip():
            return self._err("VALIDATION_ERROR", "reason is required.", account_id=account.account_id)
        try:
            requested = date.fromisoformat(requested_date or self._today())
        except (ValueError, TypeError):
            return self._err("VALIDATION_ERROR", f"requested_date '{requested_date}' is not an ISO date.",
                             requested_date=requested_date)
        for order in self.config.service_orders.values():
            if (order.account_id == account.account_id and order.order_type == order_type
                    and order.status in OPEN_ORDER_STATUSES):
                return self._err("OPEN_ORDER_EXISTS",
                                 f"Service order {order.service_order_id} of type {order_type} is still open on "
                                 f"account {account.account_id}.",
                                 account_id=account.account_id, service_order_id=order.service_order_id,
                                 order_type=order_type)
        notice = None
        if order_type == "SHUT_OFF":
            notice = self.config.notices.get(related_notice_id or account.open_notice_id or "")
            if notice is None:
                return self._err("NOTICE_NOT_SERVED", "A SHUT_OFF order requires a served termination notice.",
                                 account_id=account.account_id, notice_id=related_notice_id)
            if notice.account_id != account.account_id:
                return self._err("NOTICE_NOT_SERVED", f"Notice {notice.notice_id} does not belong to account {account.account_id}.",
                                 account_id=account.account_id, notice_id=notice.notice_id)
            if notice.status not in ("SERVED", "ISSUED"):
                return self._err("NOTICE_NOT_SERVED",
                                 f"Notice {notice.notice_id} is {notice.status}; the customer must be served first.",
                                 account_id=account.account_id, notice_id=notice.notice_id, status=notice.status)
            if notice.status != "SERVED":
                return self._err("NOTICE_NOT_SERVED",
                                 f"Notice {notice.notice_id} has not been served yet (status {notice.status}).",
                                 account_id=account.account_id, notice_id=notice.notice_id, status=notice.status)
            if notice.cutoff_date > requested.isoformat():
                return self._err("CUTOFF_DATE_NOT_REACHED",
                                 f"Notice cutoff date {notice.cutoff_date} is after the requested date {requested.isoformat()}.",
                                 account_id=account.account_id, notice_id=notice.notice_id,
                                 cutoff_date=notice.cutoff_date, requested_date=requested.isoformat())
        if order_type == "FINAL_READ" and not account.stop_date:
            return self._err("VALIDATION_ERROR",
                             f"A FINAL_READ order requires account {account.account_id} to have a stop_date.",
                             account_id=account.account_id, order_type=order_type)
        if related_bill_id and related_bill_id not in self.config.bills:
            return self._err("BILL_NOT_FOUND", f"No bill with id {related_bill_id}.", bill_id=related_bill_id)
        premise = self.config.premises.get(account.premise_id)
        order_id = self._alloc("service_order", "SO-", 6, self.config.service_orders)
        order = ServiceOrderRequest(
            service_order_id=order_id, account_id=account.account_id, premise_id=account.premise_id,
            meter_id=premise.meter_id if premise else "", order_type=order_type, priority=priority,
            reason=reason, related_notice_id=notice.notice_id if notice else None,
            related_bill_id=related_bill_id, requested_date=requested.isoformat(),
            scheduled_date=self._next_business_day(requested).isoformat(), status="REQUESTED",
            crew_id=None, completion_date=None, result_code=None, completion_notes=None,
            resulting_read_id=None, resulting_meter_id=None, notes=notes, billable_charges=[])
        self.config.service_orders[order_id] = order
        if notice is not None:
            notice.service_order_id = order_id
        account.updated_at = self.config.current_time
        return order.model_dump()

    @tool
    def record_service_order_result(self, service_order_id: Optional[str] = None, status: Optional[str] = None,
                                    completion_date: Optional[str] = None, crew_id: Optional[str] = None,
                                    result_code: Optional[str] = None, completion_notes: Optional[str] = None,
                                    reading: Optional[dict] = None, meter_id: Optional[str] = None,
                                    billable_charges: Optional[List[dict]] = None) -> dict:
        """Ingest the field result: create the read, rebind a meter, suspend or restore service.

        Args:
            service_order_id: Order being completed.
            status: IN_PROGRESS, COMPLETED or CANCELLED.
            completion_date: Date completed.
            crew_id: Crew that performed the work.
            result_code: service_order_result enum.
            completion_notes: Field notes.
            reading: {current_reading, read_date, read_source, read_type} when a read was obtained.
            meter_id: New meter id on a meter swap.
            billable_charges: [{charge_code, description, amount}] posted to the next bill.

        Returns:
            Dictionary with the completed order and its billing effects.
        """
        if not isinstance(service_order_id, str) or not service_order_id:
            return self._err("SERVICE_ORDER_NOT_FOUND", f"No service order with id {service_order_id}.",
                             service_order_id=service_order_id)
        order = self.config.service_orders.get(service_order_id)
        if order is None:
            return self._err("SERVICE_ORDER_NOT_FOUND", f"No service order with id {service_order_id}.",
                             service_order_id=service_order_id)
        if status not in ("IN_PROGRESS", "COMPLETED", "CANCELLED"):
            return self._err("VALIDATION_ERROR",
                             "status must be IN_PROGRESS, COMPLETED or CANCELLED.", status=status)
        if order.status in ("COMPLETED", "CANCELLED"):
            return self._err("INVALID_STATUS_TRANSITION",
                             f"Service order {order.service_order_id} is already {order.status}.",
                             service_order_id=order.service_order_id, status=order.status)
        if status == "IN_PROGRESS" and order.status != "REQUESTED" and order.status != "SCHEDULED":
            return self._err("INVALID_STATUS_TRANSITION",
                             f"Service order {order.service_order_id} cannot move from {order.status} to {status}.",
                             service_order_id=order.service_order_id, status=order.status)
        if result_code is not None and result_code not in REFERENCE_TABLES["service_order_result"]:
            return self._err("VALIDATION_ERROR", f"Unknown result_code '{result_code}'.",
                             result_code=result_code, allowed=REFERENCE_TABLES["service_order_result"])
        try:
            completed = date.fromisoformat(completion_date or self._today())
        except (ValueError, TypeError):
            return self._err("VALIDATION_ERROR", f"completion_date '{completion_date}' is not an ISO date.",
                             completion_date=completion_date)
        account = self.config.accounts.get(order.account_id)
        premise = self.config.premises.get(order.premise_id)
        charges: List[BillableCharge] = []
        if billable_charges is not None:
            if not isinstance(billable_charges, list):
                return self._err("VALIDATION_ERROR",
                                 "billable_charges must be a list of {charge_code, description, amount} objects.",
                                 billable_charges=billable_charges)
            for row in billable_charges:
                if not isinstance(row, dict):
                    return self._err("INVALID_BILLABLE_CHARGE",
                                     "Each billable_charges entry must be an object with charge_code, "
                                     "description and a non-negative amount.",
                                     entry=row, expected={"charge_code": "METER_TEST_FEE",
                                                          "description": "Meter test fee", "amount": 30.0})
                try:
                    charges.append(BillableCharge(**row))
                except ValidationError as exc:
                    return self._err("INVALID_BILLABLE_CHARGE", "billable_charges entry was rejected.",
                                     entry=row, problem=str(exc))
        new_meter = None
        if meter_id and order.order_type == "METER_SWAP":
            if not isinstance(meter_id, str):
                return self._err("METER_NOT_FOUND", f"No meter with id {meter_id}.", meter_id=meter_id)
            new_meter = self.config.meters.get(meter_id)
            if new_meter is None:
                return self._err("METER_NOT_FOUND", f"No meter with id {meter_id}.", meter_id=meter_id)
        if status == "COMPLETED" and order.order_type == "RESTORE_SERVICE" and account is not None:
            settled = self._total_due(account.account_id) <= 0.0
            plan = self.config.plans.get(account.active_plan_id) if account.active_plan_id else None
            has_plan = plan is not None and plan.status == "ACTIVE"
            has_hold = bool(self._active_holds(account.account_id, self._today()))
            if not (settled or has_plan or has_hold):
                return self._err("RESTORATION_NOT_AUTHORIZED",
                                 f"Arrears of {self._total_due(account.account_id):.2f} are unsettled and no plan or "
                                 "hold is in place; restoration cannot proceed.",
                                 account_id=account.account_id, service_order_id=order.service_order_id,
                                 arrears=self._total_due(account.account_id))
        if (status == "COMPLETED" and account is not None and account.service_status == "CLOSED"
                and (bool(charges) or order.order_type in ("METER_SWAP", "RESTORE_SERVICE", "SHUT_OFF"))):
            return self._err("ACCOUNT_CLOSED",
                             f"Account {account.account_id} is CLOSED and cannot take new field charges.",
                             account_id=account.account_id, service_order_id=order.service_order_id)
        prepared: Optional[dict] = None
        if (status == "COMPLETED" and reading is not None
                and order.order_type in ("FINAL_READ", "METER_REREAD", "METER_TEST", "LEAK_INVESTIGATION")):
            if not isinstance(reading, dict):
                return self._err("VALIDATION_ERROR",
                                 "reading must be an object {current_reading, read_date, read_source, read_type}.",
                                 reading=reading)
            prepared = self._prepare_read(
                meter_id=order.meter_id, premise_id=order.premise_id,
                read_date=reading.get("read_date") or completed.isoformat(),
                current_reading=reading.get("current_reading"),
                read_source=reading.get("read_source") or "FIELD",
                read_type=reading.get("read_type") or ("FINAL" if order.order_type == "FINAL_READ" else "ACTUAL"),
                service_order_id=order.service_order_id, note=completion_notes)
            if isinstance(prepared, dict) and "error" in prepared:
                return prepared
        # every input is validated; state is mutated only from here on
        order.status = status
        order.crew_id = crew_id or order.crew_id
        order.result_code = result_code
        order.completion_notes = completion_notes
        if status == "COMPLETED":
            order.completion_date = completed.isoformat()
        if billable_charges is not None:
            order.billable_charges = charges
        notice_status = None
        premise_status = None
        resulting_read_id = None
        if status == "COMPLETED" and account is not None:
            for charge in charges:
                tx_id = self._alloc("transaction", "FT-", 8, self.config.transactions)
                ft_type = "MISC_CHARGE"
                if charge.charge_code.upper() in ("METER_SWAP_FEE", "METER_TEST_FEE", "RECONNECT_FEE"):
                    ft_type = charge.charge_code.upper()
                self.config.transactions[tx_id] = FinancialTransaction(
                    transaction_id=tx_id, account_id=account.account_id, ft_type=ft_type,
                    amount=round(charge.amount, 2), currency=self.config.profile.currency,
                    posting_date=self._today(), effective_date=completed.isoformat(),
                    due_date=(self._today_date() + timedelta(days=self.config.profile.bill_due_days)).isoformat(),
                    status="POSTED", open_amount=round(charge.amount, 2), aging_bucket="CURRENT",
                    reference=TransactionReference(service_order_id=order.service_order_id),
                    description=charge.description or charge.charge_code, created_by="desk_operator")
            if prepared is not None:
                read = self._commit_read(prepared)
                resulting_read_id = read.read_id
                order.resulting_read_id = resulting_read_id
            if order.order_type == "METER_SWAP" and new_meter is not None:
                old_meter = self.config.meters.get(order.meter_id)
                if old_meter is not None:
                    old_meter.status = "REMOVED"
                    old_meter.premise_id = ""
                new_meter.premise_id = order.premise_id
                new_meter.status = "IN_SERVICE"
                new_meter.install_date = completed.isoformat()
                order.resulting_meter_id = new_meter.meter_id
                if premise is not None:
                    premise.meter_id = new_meter.meter_id
                if not any(c.charge_code.upper() == "METER_SWAP_FEE" for c in charges):
                    fee = 60.00
                    tx_id = self._alloc("transaction", "FT-", 8, self.config.transactions)
                    self.config.transactions[tx_id] = FinancialTransaction(
                        transaction_id=tx_id, account_id=account.account_id, ft_type="METER_SWAP_FEE",
                        amount=fee, currency=self.config.profile.currency, posting_date=self._today(),
                        effective_date=completed.isoformat(),
                        due_date=(self._today_date() + timedelta(days=self.config.profile.bill_due_days)).isoformat(),
                        status="POSTED", open_amount=fee, aging_bucket="CURRENT",
                        reference=TransactionReference(service_order_id=order.service_order_id),
                        description="Meter swap fee", created_by="desk_operator")
                    order.billable_charges = list(order.billable_charges) + [
                        BillableCharge(charge_code="METER_SWAP_FEE", description="Meter swap fee", amount=fee)]
            if order.order_type == "SHUT_OFF":
                if premise is not None:
                    premise.service_status = "SUSPENDED"
                    premise_status = premise.service_status
                account.service_status = "SUSPENDED"
                notice = self.config.notices.get(order.related_notice_id) if order.related_notice_id else None
                if notice is not None:
                    notice.status = "SHUT_OFF"
                    notice_status = notice.status
                account.delinquency_stage = "SUSPENDED"
            if order.order_type == "RESTORE_SERVICE":
                if premise is not None:
                    premise.service_status = "ACTIVE"
                    premise_status = premise.service_status
                if account.service_status == "SUSPENDED":
                    account.service_status = "ACTIVE"
                account.delinquency_stage = "RESTORED"
                if not any(c.charge_code.upper() == "RECONNECT_FEE" for c in charges):
                    fee = round(self.config.profile.reconnect_fee, 2)
                    tx_id = self._alloc("transaction", "FT-", 8, self.config.transactions)
                    self.config.transactions[tx_id] = FinancialTransaction(
                        transaction_id=tx_id, account_id=account.account_id, ft_type="RECONNECT_FEE",
                        amount=fee, currency=self.config.profile.currency, posting_date=self._today(),
                        effective_date=completed.isoformat(),
                        due_date=(self._today_date() + timedelta(days=self.config.profile.bill_due_days)).isoformat(),
                        status="POSTED", open_amount=fee, aging_bucket="CURRENT",
                        reference=TransactionReference(service_order_id=order.service_order_id),
                        description="Service restoration charge", created_by="desk_operator")
                    order.billable_charges = list(order.billable_charges) + [
                        BillableCharge(charge_code="RECONNECT_FEE", description="Service restoration charge", amount=fee)]
            account.delinquency_stage = self._compute_stage(account, self._today()) if order.order_type not in (
                "SHUT_OFF", "RESTORE_SERVICE") else account.delinquency_stage
            account.updated_at = self.config.current_time
        return {"service_order_id": order.service_order_id, "status": order.status,
                "completion_date": order.completion_date, "crew_id": order.crew_id,
                "result_code": order.result_code, "completion_notes": order.completion_notes,
                "resulting_read_id": resulting_read_id, "resulting_meter_id": order.resulting_meter_id,
                "premise_service_status": premise_status, "notice_id": order.related_notice_id,
                "notice_status": notice_status,
                "billable_charges": [c.model_dump() for c in order.billable_charges]}

    # ------------------------------------------------------------------ audit

    @tool
    def list_deadlines(self, category: Optional[str] = None, account_id: Optional[str] = None,
                       entity_type: Optional[str] = None, entity_id: Optional[str] = None,
                       due_from: Optional[str] = None, due_to: Optional[str] = None,
                       horizon_days: int = 45, include_overdue: bool = True,
                       as_of: Optional[str] = None) -> dict:
        """Derived dated obligations recomputed against the profile clock.

        Args:
            category: deadline_type filter.
            account_id: Filter to one account.
            entity_type: Entity type filter.
            entity_id: Entity id filter.
            due_from: Window start.
            due_to: Window end.
            horizon_days: Days ahead of today to include.
            include_overdue: Include overdue deadlines.
            as_of: Evaluation date; defaults to today.

        Returns:
            Dictionary with the deadline inventory and status counts.
        """
        if horizon_days < 0:
            return self._err("INVALID_HORIZON", "horizon_days must be zero or greater.",
                             horizon_days=horizon_days)
        try:
            as_of_date = date.fromisoformat(as_of) if as_of else self._today_date()
            window_start = date.fromisoformat(due_from) if due_from else as_of_date
            window_end = date.fromisoformat(due_to) if due_to else as_of_date + timedelta(days=horizon_days)
        except ValueError:
            return self._err("VALIDATION_ERROR", "as_of, due_from and due_to must be ISO dates.",
                             as_of=as_of, due_from=due_from, due_to=due_to)
        if window_end < window_start:
            return self._err("VALIDATION_ERROR", "due_to must not precede due_from.",
                             due_from=due_from, due_to=due_to)
        if account_id and account_id not in self.config.accounts:
            return self._err("ACCOUNT_NOT_FOUND", f"No account with id {account_id}.", account_id=account_id)
        as_of_iso = as_of_date.isoformat()
        profile = self.config.profile
        rows: List[dict] = []
        for bill in sorted(self.config.bills.values(), key=lambda b: b.bill_id):
            if bill.status != "FINAL" or not bill.due_date:
                continue
            tx = self.config.transactions.get(bill.ledger_transaction_id or "")
            open_amount = tx.open_amount if tx is not None else bill.total_due
            if open_amount <= 0:
                continue
            rows.append(self._deadline(0, "BILL_DUE", "BILL", bill.bill_id, bill.account_id,
                                       f"Bill {bill.bill_id} due", bill.bill_date, bill.due_date, as_of_iso,
                                       f"Late fee of {profile.late_fee_rate_percent}% may be assessed after "
                                       f"{(date.fromisoformat(bill.due_date) + timedelta(days=profile.late_fee_grace_days)).isoformat()}",
                                       "UtilityProfile.bill_due_days"))
            penalty_date = (date.fromisoformat(bill.due_date) + timedelta(days=profile.late_fee_grace_days)).isoformat()
            has_fee = any(t.account_id == bill.account_id and t.ft_type == "LATE_FEE"
                          and t.reference.bill_id == bill.bill_id for t in self.config.transactions.values())
            if not has_fee and bill.bill_type != "PENALTY":
                rows.append(self._deadline(0, "PENALTY_ASSESSMENT", "BILL", bill.bill_id, bill.account_id,
                                           "Late fee assessment date", bill.due_date, penalty_date, as_of_iso,
                                           "Penalty is added to the account balance",
                                           "UtilityProfile.late_fee_grace_days"))
        for notice in sorted(self.config.notices.values(), key=lambda n: n.notice_id):
            if notice.status in TERMINAL_NOTICE_STATUSES:
                continue
            rows.append(self._deadline(0, "NOTICE_CUTOFF", "SHUTOFF_NOTICE", notice.notice_id, notice.account_id,
                                       "Earliest lawful termination date", notice.issue_date, notice.cutoff_date,
                                       as_of_iso, "Service may be shut off on or after this date",
                                       "52 Pa. Code § 56.11; prohibited weekdays and holidays skipped"))
            if notice.hearing_rights_deadline:
                rows.append(self._deadline(0, "HEARING_RIGHTS", "SHUTOFF_NOTICE", notice.notice_id,
                                           notice.account_id, "Customer right to contest the notice",
                                           notice.issue_date, notice.hearing_rights_deadline, as_of_iso,
                                           "Customer may request a hearing", "52 Pa. Code § 56.11"))
        for hold in sorted(self.config.holds.values(), key=lambda h: h.hold_id):
            if hold.status != "ACTIVE":
                continue
            rows.append(self._deadline(0, "HOLD_EXPIRY", "HARDSHIP_HOLD", hold.hold_id, hold.account_id,
                                       f"{hold.hold_type} protection expires", hold.start_date, hold.expiry_date,
                                       as_of_iso, "A notice may issue the next lawful day",
                                       "UtilityProfile.medical_protection_days"))
        for plan in sorted(self.config.plans.values(), key=lambda p: p.plan_id):
            if plan.status != "ACTIVE":
                continue
            pending = sorted([i for i in plan.installment_schedule if i.status != "PAID"], key=lambda i: i.number)
            if pending:
                rows.append(self._deadline(0, "PLAN_INSTALLMENT_DUE", "PAYMENT_PLAN", plan.plan_id,
                                           plan.account_id,
                                           f"Installment {pending[0].number} of {plan.installment_count} due",
                                           plan.created_at[:10], pending[0].due_date, as_of_iso,
                                           "Two consecutive misses default the plan and resume the ladder",
                                           "UtilityProfile.plan_max_installments"))
                if len(pending) > 1:
                    rows.append(self._deadline(0, "PLAN_DEFAULT", "PAYMENT_PLAN", plan.plan_id, plan.account_id,
                                               "Plan defaults if the next two installments are missed",
                                               plan.created_at[:10], pending[1].due_date, as_of_iso,
                                               "Full arrearage becomes immediately due",
                                               "UtilityProfile.plan_max_installments"))
        for account in sorted(self.config.accounts.values(), key=lambda a: a.account_id):
            if account.refund_due_date:
                rows.append(self._deadline(0, "FINAL_BILL_REFUND", "ACCOUNT", account.account_id,
                                           account.account_id, "Refund credit balance after final bill",
                                           account.stop_date or account.start_date, account.refund_due_date,
                                           as_of_iso, "Unclaimed credits reportable; audit violation",
                                           "UtilityProfile.final_bill_refund_days"))
            if account.deposit_held > 0:
                eligible = (date.fromisoformat(account.start_date) + timedelta(days=365)).isoformat()
                rows.append(self._deadline(0, "DEPOSIT_REFUND_ELIGIBLE", "ACCOUNT", account.account_id,
                                           account.account_id, "Deposit refund eligibility after 12 on-time months",
                                           account.start_date, eligible, as_of_iso,
                                           "Deposit plus interest should be refunded",
                                           "UtilityProfile.deposit_interest_rate_percent"))
            if account.budget_billing.enrolled:
                year = as_of_date.year
                trueup = date(year, profile.budget_billing_trueup_month, 1)
                if trueup < as_of_date:
                    trueup = date(year + 1, profile.budget_billing_trueup_month, 1)
                rows.append(self._deadline(0, "BUDGET_TRUEUP", "ACCOUNT", account.account_id, account.account_id,
                                           "Budget-billing true-up settles", account.start_date,
                                           trueup.isoformat(), as_of_iso,
                                           "Difference between levelized and actual use is settled",
                                           "UtilityProfile.budget_billing_trueup_month"))
            if account.service_status == "PENDING" and account.next_read_date:
                rows.append(self._deadline(0, "FIRST_READ_DUE", "ACCOUNT", account.account_id,
                                           account.account_id, "First meter read due", account.start_date,
                                           account.next_read_date, as_of_iso,
                                           "Billing cannot start without a first read",
                                           "UtilityProfile.billing_cycle_count"))
        for order in sorted(self.config.service_orders.values(), key=lambda o: o.service_order_id):
            if order.status in OPEN_ORDER_STATUSES and order.scheduled_date:
                rows.append(self._deadline(0, "SERVICE_ORDER_APPOINTMENT", "SERVICE_ORDER",
                                           order.service_order_id, order.account_id,
                                           f"{order.order_type} field appointment", order.requested_date,
                                           order.scheduled_date, as_of_iso,
                                           "Missed appointments delay reads, shutoffs and restorations",
                                           "UtilityProfile.business_day_calendar"))
        filtered = []
        for row in rows:
            due = date.fromisoformat(row["due_date"])
            if due < window_start or due > window_end:
                continue
            if not include_overdue and due < as_of_date:
                continue
            if category and row["category"] != category:
                continue
            if account_id and row["account_id"] != account_id:
                continue
            if entity_type and row["entity_type"] != entity_type:
                continue
            if entity_id and row["entity_id"] != entity_id:
                continue
            filtered.append(row)
        filtered.sort(key=lambda r: (r["due_date"], r["category"], r["entity_id"]))
        for index, row in enumerate(filtered, start=1):
            row["deadline_id"] = f"DL-{as_of_iso[:4]}-{index:06d}"
        counts = {"UPCOMING": 0, "DUE_TODAY": 0, "OVERDUE": 0, "SATISFIED": 0}
        for row in filtered:
            counts[row["status"]] = counts.get(row["status"], 0) + 1
        return {"as_of_date": as_of_iso, "horizon_days": horizon_days, "deadlines": filtered,
                "counts": counts}

    @tool
    def check_billing_compliance(self, account_id: Optional[str] = None, as_of_date: Optional[str] = None,
                                 horizon_days: int = 30) -> dict:
        """Audit gate returning termination, penalty, estimate and plan violations and warnings.

        Args:
            account_id: Scope to one account; omit to audit all.
            as_of_date: Evaluation date; defaults to today.
            horizon_days: Look-ahead window in days.

        Returns:
            Dictionary with violations, warnings and counts.
        """
        if horizon_days < 0:
            return self._err("INVALID_HORIZON", "horizon_days must be zero or greater.",
                             horizon_days=horizon_days)
        try:
            as_of = (date.fromisoformat(as_of_date) if as_of_date else self._today_date()).isoformat()
        except ValueError:
            return self._err("VALIDATION_ERROR", f"as_of_date '{as_of_date}' is not an ISO date.",
                             as_of_date=as_of_date)
        if account_id and account_id not in self.config.accounts:
            return self._err("ACCOUNT_NOT_FOUND", f"No account with id {account_id}.", account_id=account_id)
        profile = self.config.profile
        accounts = ([self.config.accounts[account_id]] if account_id
                    else sorted(self.config.accounts.values(), key=lambda a: a.account_id))
        scope_ids = [a.account_id for a in accounts]
        violations: List[dict] = []
        warnings: List[dict] = []
        for notice in sorted(self.config.notices.values(), key=lambda n: n.notice_id):
            if notice.account_id not in scope_ids:
                continue
            issue = date.fromisoformat(notice.issue_date)
            cutoff = date.fromisoformat(notice.cutoff_date)
            if (cutoff - issue).days < profile.notice_days_before_termination:
                violations.append({
                    "code": "TERMINATION_NOTICE_PERIOD_SHORT", "severity": "HIGH",
                    "entity_type": "SHUTOFF_NOTICE", "entity_id": notice.notice_id,
                    "account_id": notice.account_id,
                    "detail": f"Cutoff date {notice.cutoff_date} is {(cutoff - issue).days} days after issue date "
                              f"{notice.issue_date}; {profile.notice_days_before_termination} days required.",
                    "rule": "52 Pa. Code § 56.11; UtilityProfile.notice_days_before_termination",
                    "consequence": "Improper termination; service must be restored at no charge and the notice reissued",
                    "remedy": "cancel_shutoff_notice + issue_shutoff_notice"})
            if not self._is_lawful_termination_day(cutoff):
                violations.append({
                    "code": "CUTOFF_DATE_ON_PROHIBITED_DAY", "severity": "MEDIUM",
                    "entity_type": "SHUTOFF_NOTICE", "entity_id": notice.notice_id,
                    "account_id": notice.account_id,
                    "detail": f"Cutoff date {notice.cutoff_date} falls on a prohibited termination day "
                              f"({cutoff.strftime('%A').upper()}).",
                    "rule": "UtilityProfile.prohibited_termination_weekdays",
                    "consequence": "Field termination must not be executed that day",
                    "remedy": "cancel_shutoff_notice then reissue with recomputed cutoff"})
            account = self.config.accounts.get(notice.account_id)
            if account is not None and self._protective_reasons(account, notice.issue_date):
                violations.append({
                    "code": "NOTICE_ISSUED_ON_PROTECTED_ACCOUNT", "severity": "HIGH",
                    "entity_type": "SHUTOFF_NOTICE", "entity_id": notice.notice_id,
                    "account_id": notice.account_id,
                    "detail": f"Account held protection on the issue date {notice.issue_date}: "
                              f"{[r['type'] for r in self._protective_reasons(account, notice.issue_date)]}.",
                    "rule": "52 Pa. Code Ch. 14 winter moratorium; medical protection",
                    "consequence": "Notice void ab initio",
                    "remedy": "cancel_shutoff_notice(cancellation_reason=\"PROTECTED_ACCOUNT\")"})
            if (notice.status in ("ISSUED", "SERVED")
                    and date.fromisoformat(notice.cutoff_date) < date.fromisoformat(as_of)
                    and not notice.service_order_id):
                warnings.append({
                    "code": "CUTOFF_PASSED_WITHOUT_SERVICE_ORDER", "entity_type": "SHUTOFF_NOTICE",
                    "entity_id": notice.notice_id, "account_id": notice.account_id,
                    "detail": f"Notice cutoff {notice.cutoff_date} has passed with no shutoff service order filed.",
                    "rule": "UtilityProfile.notice_days_before_termination",
                    "remedy": "request_service_order(order_type=\"SHUT_OFF\")"})
        for tx in sorted(self.config.transactions.values(), key=lambda t: t.transaction_id):
            if tx.account_id not in scope_ids or tx.ft_type != "LATE_FEE":
                continue
            bill = self.config.bills.get(tx.reference.bill_id or "")
            if bill is None or not bill.due_date or bill.bill_type in ("PENALTY", "BUDGET_TRUEUP"):
                continue
            eligible = (date.fromisoformat(bill.due_date) + timedelta(days=profile.late_fee_grace_days)).isoformat()
            if tx.posting_date < eligible:
                violations.append({
                    "code": "PENALTY_ASSESSED_EARLY", "severity": "MEDIUM",
                    "entity_type": "TRANSACTION", "entity_id": tx.transaction_id, "account_id": tx.account_id,
                    "detail": f"Late fee posted {tx.posting_date} before the grace window closed on {eligible}.",
                    "rule": "UtilityProfile.late_fee_grace_days",
                    "consequence": "Penalty must be reversed",
                    "remedy": "create_adjustment(reason_code=\"PENALTY_REVERSAL\")"})
        for account in accounts:
            holds = self._active_holds(account.account_id, as_of)
            past_due = self._past_due(account.account_id, as_of)
            if past_due > 0 and account.delinquency_stage == "CURRENT":
                warnings.append({
                    "code": "LEDGER_AGING_IMBALANCE", "entity_type": "ACCOUNT", "entity_id": account.account_id,
                    "detail": f"Past due {past_due:.2f} but the ladder stage is CURRENT.",
                    "rule": "Delinquency ladder offsets",
                    "remedy": "recompute the stage by posting a payment or running assess_late_fees"})
            credit = self._credit_pool(account.account_id)
            if credit > 0:
                oldest_credit = min([t.posting_date for t in self.config.transactions.values()
                                     if t.account_id == account.account_id and t.status == "POSTED"
                                     and t.open_amount < 0] or [as_of])
                age = (date.fromisoformat(as_of) - date.fromisoformat(oldest_credit)).days
                if age > 90:
                    warnings.append({
                        "code": "UNAPPLIED_CREDIT_AGING", "entity_type": "ACCOUNT",
                        "entity_id": account.account_id,
                        "detail": f"Unapplied credit of {credit:.2f} held {age} days.",
                        "rule": "Credit-balance handling",
                        "remedy": "create_adjustment or refund on account closure"})
            reads = sorted([r for r in self.config.reads.values()
                            if r.account_id == account.account_id and r.status != "VOID"],
                           key=lambda r: (r.read_date, r.read_id))
            consecutive = 0
            for read in reversed(reads):
                if read.read_type == "ESTIMATED":
                    consecutive += 1
                else:
                    break
            if consecutive >= profile.max_consecutive_estimated_reads:
                warnings.append({
                    "code": "ESTIMATED_READ_LIMIT_NEAR", "entity_type": "ACCOUNT",
                    "entity_id": account.account_id,
                    "detail": f"{consecutive} consecutive estimated reads; a further estimate will be refused "
                              "until an actual read is obtained.",
                    "rule": "UtilityProfile.max_consecutive_estimated_reads",
                    "remedy": "request_service_order(order_type=\"METER_REREAD\")"})
            plan = self.config.plans.get(account.active_plan_id) if account.active_plan_id else None
            if plan is not None and plan.status == "ACTIVE":
                missed = [i for i in plan.installment_schedule
                          if i.status != "PAID" and i.due_date < as_of]
                if len(missed) >= 2:
                    violations.append({
                        "code": "PLAN_DEFAULT_NOT_APPLIED", "severity": "HIGH",
                        "entity_type": "PAYMENT_PLAN", "entity_id": plan.plan_id,
                        "account_id": account.account_id,
                        "detail": f"{len(missed)} plan installments are past due but the plan is still ACTIVE.",
                        "rule": "UtilityProfile.plan_max_installments; two consecutive misses default the plan",
                        "consequence": "The full arrearage is immediately due and the ladder resumes",
                        "remedy": "default the plan and reissue the delinquency notices"})
            for bill in sorted(self.config.bills.values(), key=lambda b: b.bill_id):
                if bill.account_id != account.account_id or bill.status != "DRAFT":
                    continue
                age = (date.fromisoformat(as_of) - date.fromisoformat(bill.bill_date)).days
                if age > 10:
                    warnings.append({
                        "code": "BILL_LEFT_IN_DRAFT", "entity_type": "BILL", "entity_id": bill.bill_id,
                        "account_id": account.account_id,
                        "detail": f"Draft bill for period {bill.period_start}..{bill.period_end} not finalised "
                                  f"after {age} days.",
                        "rule": "Billing cycle close", "remedy": "generate_bill"})
            if account.service_status == "CLOSED" and account.refund_due_date and as_of > account.refund_due_date:
                credit = self._credit_pool(account.account_id)
                if credit > 0:
                    violations.append({
                        "code": "FINAL_REFUND_OVERDUE", "severity": "MEDIUM", "entity_type": "ACCOUNT",
                        "entity_id": account.account_id, "account_id": account.account_id,
                        "detail": f"Credit of {credit:.2f} was due for refund by {account.refund_due_date}.",
                        "rule": "UtilityProfile.final_bill_refund_days",
                        "consequence": "Unclaimed credits reportable",
                        "remedy": "refund the credit balance"})
        return {"as_of_date": as_of, "horizon_days": horizon_days,
                "scope": account_id or "ALL", "violations": violations, "warnings": warnings,
                "counts": {"violations": len(violations), "warnings": len(warnings)},
                "checked_at": self.config.current_time}

    # ------------------------------------------------------------------ time advance

    def _advance(self, new_time: str):
        self.config.current_time = new_time
        today = new_time[:10]
        for hold in sorted(self.config.holds.values(), key=lambda h: h.hold_id):
            if hold.status == "ACTIVE" and hold.expiry_date < today:
                hold.status = "EXPIRED"
                hold.release_reason = "Certification expired"
                account = self.config.accounts.get(hold.account_id)
                if account is not None:
                    account.active_hold_ids = [h for h in account.active_hold_ids if h != hold.hold_id]
        for plan in sorted(self.config.plans.values(), key=lambda p: p.plan_id):
            if plan.status != "ACTIVE":
                continue
            missed = [i for i in sorted(plan.installment_schedule, key=lambda i: i.number)
                      if i.status != "PAID" and i.due_date < today]
            plan.missed_installments = len(missed)
            if len(missed) >= 2:
                plan.status = "DEFAULTED"
                plan.default_date = today
                account = self.config.accounts.get(plan.account_id)
                if account is not None and account.active_plan_id == plan.plan_id:
                    account.active_plan_id = None
                    account.delinquency_stage = self._compute_stage(account, today)
                    account.updated_at = new_time
        for account in sorted(self.config.accounts.values(), key=lambda a: a.account_id):
            if account.service_status in ("ACTIVE", "SUSPENDED", "PENDING"):
                account.delinquency_stage = self._compute_stage(account, today)
        return self.config


TOOL_CLASS = WaterUtilityBillingDesk
