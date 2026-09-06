"""PayrollDesk — US employer payroll and compliance platform.

Reproduces the Gusto Embedded Payroll API for companies, employees, jobs and
compensations, pay schedules, pay periods, payroll runs, pay stubs, contractor
payments, and tax filings. All state lives in ``self.config`` so a full dump of
the environment can be captured with ``model_dump()``.

Everything is deterministic: UUIDs and version tokens are derived from an
incrementing counter plus fixed strings (never ``random``/``hash``/clock), and
every collection is emitted in sorted order.
"""

import hashlib
import re
from datetime import date, datetime, time, timedelta
from typing import Dict, List, Optional

from pydantic import BaseModel, Field

from src.utils.decorator import tool


# ---------------------------------------------------------------------------
# Reference data
# ---------------------------------------------------------------------------

FREQUENCIES = {"Every week", "Every other week", "Twice per month", "Monthly"}
PAYMENT_UNITS = {"Hour", "Salary", "Commission", "Piecework"}
FLSA_STATUSES = {"Exempt", "Nonexempt"}
PAYMENT_METHODS = {"Direct Deposit", "Check"}
FILING_STATUSES = {
    "Single",
    "Married Filing Jointly",
    "Married Filing Separately",
    "Head of Household",
}
ONBOARDING_STATUSES = {
    "onboarding_completed",
    "admin_onboarding_incomplete",
    "self_onboarding_pending_invite",
    "self_onboarding_invited",
    "self_onboarding_invite_overdue",
    "self_onboarding_invite_expired",
}

SS_WAGE_BASE = 184500.0
SS_RATE = 0.062
MEDICARE_RATE = 0.0145
ADDITIONAL_MEDICARE_RATE = 0.009
ADDITIONAL_MEDICARE_THRESHOLD = 200000.0
FUTA_WAGE_BASE = 7000.0
FUTA_FULL_RATE = 0.06
FUTA_EFFECTIVE_RATE = 0.006
SUPPLEMENTAL_RATE = 0.22
SUPPLEMENTAL_OVER_RATE = 0.37
SUPPLEMENTAL_THRESHOLD = 1000000.0
GARNISHMENT_CAP_RATE = 0.25

STANDARD_DEDUCTIONS = {
    "Single": 16100.0,
    "Married Filing Separately": 16100.0,
    "Married Filing Jointly": 32200.0,
    "Head of Household": 24150.0,
}

BRACKETS = {
    "Single": [
        (0.10, 12400), (0.12, 50400), (0.22, 105700), (0.24, 201775),
        (0.32, 256225), (0.35, 640600), (0.37, None),
    ],
    "Married Filing Separately": [
        (0.10, 12400), (0.12, 50400), (0.22, 105700), (0.24, 201775),
        (0.32, 256225), (0.35, 640600), (0.37, None),
    ],
    "Married Filing Jointly": [
        (0.10, 24800), (0.12, 100800), (0.22, 211400), (0.24, 403550),
        (0.32, 512450), (0.35, 768700), (0.37, None),
    ],
    "Head of Household": [
        (0.10, 17700), (0.12, 67450), (0.22, 105700), (0.24, 201775),
        (0.32, 256200), (0.35, 640600), (0.37, None),
    ],
}

# Flat employee state income-tax rates (simplified percentage method).
STATE_INCOME_RATES = {
    "CA": 0.010, "NY": 0.040, "NJ": 0.015, "MA": 0.050, "PA": 0.0307,
    "IL": 0.0495, "CT": 0.050, "VT": 0.036, "RI": 0.0375, "ME": 0.0715,
    "NC": 0.0475, "SC": 0.070, "GA": 0.0549, "VA": 0.0575, "MD": 0.050,
    "DE": 0.066, "WV": 0.065, "OH": 0.0399, "MI": 0.0425, "IN": 0.0305,
    "KY": 0.050, "WI": 0.0765, "MN": 0.0795, "IA": 0.060, "MO": 0.0495,
    "AR": 0.055, "LA": 0.0425, "MS": 0.050, "AL": 0.050, "OK": 0.0475,
    "KS": 0.057, "NE": 0.0664, "ND": 0.029, "MT": 0.0675, "ID": 0.058,
    "UT": 0.0495, "AZ": 0.025, "NM": 0.049, "CO": 0.0455,
    # No state income tax
    "AK": 0.0, "FL": 0.0, "NV": 0.0, "NH": 0.0, "SD": 0.0, "TN": 0.0,
    "TX": 0.0, "WY": 0.0, "WA": 0.0,
}

# Employer-only state unemployment tax (rate, wage base).
SUTA_RATES = {
    "CA": (0.034, 7000),
    "NY": (0.054, 12800),
    "TX": (0.027, 9000),
    "FL": (0.027, 7000),
    "NJ": (0.034, 44800),
}

STATE_AGENCIES = {
    "CA": "Employment Development Department",
    "NY": "New York State Department of Taxation and Finance",
    "TX": "Texas Workforce Commission",
    "FL": "Florida Department of Revenue",
    "NJ": "New Jersey Department of Labor and Workforce Development",
}

ERROR_MESSAGES = {
    "not_found": "The requested resource was not found.",
    "invalid_attribute_value": "An attribute value is invalid.",
    "invalid_operation": "The requested operation is not allowed in the current state.",
    "version_conflict": "The supplied version is stale; re-fetch the latest version and retry.",
    "invalid_ssn": "The supplied SSN is invalid.",
    "payroll_not_calculated": "The payroll has not been calculated.",
    "submission_blocked": "The payroll cannot be submitted due to blocking issues.",
    "payroll_deadline_passed": "The payroll deadline has passed.",
    "insufficient_funds": "Insufficient funds to complete the transaction.",
    "not_cancellable": "The payroll is no longer cancellable.",
    "group_not_cancellable": "The contractor payment group is not cancellable.",
    "incomplete_data": "The filing data is incomplete.",
    "already_filed": "The filing has already been submitted.",
}

FIXED_COMPENSATION_TYPES = [
    {"name": "Bonus"},
    {"name": "Commission"},
    {"name": "Correction Payment"},
    {"name": "Cash Tips"},
    {"name": "Paycheck Tips"},
]


# ---------------------------------------------------------------------------
# Database schema — Pydantic v2 models
# ---------------------------------------------------------------------------

class Address(BaseModel):
    """Physical address used by companies, employees, and contractors."""

    street_1: str = Field(..., description="Street address line 1")
    street_2: Optional[str] = Field(None, description="Street address line 2")
    city: str = Field(..., description="City name")
    state: str = Field(..., description="2-letter state code")
    zip: str = Field(..., description="ZIP code")
    country: str = Field("USA", description="Country code")


class W4Elections(BaseModel):
    """Federal Form W-4 withholding elections."""

    filing_status: str = Field("Single", description="Single, Married Filing Jointly, Head of Household, or Married Filing Separately")
    multiple_jobs: bool = Field(False, description="True when the employee or spouse holds multiple jobs (Step 2)")
    dependents_amount: float = Field(0, ge=0, description="Step 3 dependent credit dollar amount")
    other_income: float = Field(0, ge=0, description="Step 4(a) other income")
    deductions: float = Field(0, ge=0, description="Step 4(b) deductions")
    extra_withholding: float = Field(0, ge=0, description="Step 4(c) extra withholding per pay period")


class EmployeeBankAccount(BaseModel):
    """Bank account used for direct deposit."""

    name: str = Field("", description="Account holder name")
    routing_number: str = Field("", description="Routing number")
    account_number: str = Field("", description="Account number, returned masked")
    account_type: str = Field("Checking", description="Checking or Savings")


class BankAccount(BaseModel):
    """Company funding account."""

    uuid: str = Field(..., description="Bank account UUID")
    name: str = Field("", description="Account name")
    routing_number: str = Field("", description="Routing number")
    account_number: str = Field("", description="Account number, returned masked")
    account_type: str = Field("Checking", description="Checking or Savings")
    balance: float = Field(0, ge=0, description="Available funds; payroll ACH debits reduce it")


class YearToDate(BaseModel):
    """Running annual wage bases and withholding amounts for an employee."""

    gross_pay: float = Field(0, ge=0, description="YTD gross pay")
    social_security_wages: float = Field(0, ge=0, description="YTD Social Security wages")
    medicare_wages: float = Field(0, ge=0, description="YTD Medicare wages")
    federal_income_tax_withheld: float = Field(0, ge=0, description="YTD federal income tax withheld")
    social_security_tax_withheld: float = Field(0, ge=0, description="YTD Social Security tax withheld")
    medicare_tax_withheld: float = Field(0, ge=0, description="YTD Medicare tax withheld")
    futa_wages: float = Field(0, ge=0, description="YTD FUTA wages")
    suta_wages: float = Field(0, ge=0, description="YTD state unemployment wages")
    supplemental_wages: float = Field(0, ge=0, description="YTD supplemental wages")


class Location(BaseModel):
    """Physical location of a company."""

    uuid: str = Field(..., description="Location UUID")
    company_uuid: str = Field(..., description="Owning company UUID")
    version: str = Field(..., description="Concurrency token")
    street_1: str = Field(..., description="Street address line 1")
    street_2: Optional[str] = Field(None, description="Street address line 2")
    city: str = Field(..., description="City name")
    state: str = Field(..., description="2-letter state code")
    zip: str = Field(..., description="ZIP code")
    country: str = Field("USA", description="Country code")
    phone_number: Optional[str] = Field(None, description="Contact phone")
    mailing_address: bool = Field(False, description="True when this is the mailing address")
    filing_address: bool = Field(False, description="True when this is the tax filing address")


class Company(BaseModel):
    """The employer tenant that owns locations, bank accounts, and schedules."""

    uuid: str = Field(..., description="Company UUID used as company_uuid in company-scoped calls")
    legal_name: str = Field(..., max_length=200, description="Legal entity name")
    name: str = Field(..., description="Doing-business-as name; defaults to legal_name")
    ein: str = Field(..., description="Employer Identification Number like 12-3456789")
    version: str = Field(..., description="Optimistic concurrency token, changed on every update")
    address: Address = Field(..., description="Company address determining state tax obligations")
    filing_state: str = Field(..., description="2-letter state used for SUTA rate lookup")
    locations: List[Location] = Field(default_factory=list, description="Company locations")
    bank_account: Optional[BankAccount] = Field(None, description="Funding account for payroll debits")
    deposit_schedule: str = Field("monthly", description="Derived deposit schedule: monthly or semiweekly")
    federal_tax_liability_ytd: float = Field(0, ge=0, description="Running annual federal tax liability")
    futa_credit_reduction: bool = Field(False, description="True means FUTA paid at 6.0%, false at 0.6% effective")
    cash_balance: float = Field(100000.0, ge=0, description="Company operating cash")


class Employee(BaseModel):
    """A W-2 worker."""

    uuid: str = Field(..., description="Employee UUID")
    company_uuid: str = Field(..., description="Owning company UUID")
    first_name: str = Field(..., description="Legal first name")
    last_name: str = Field(..., description="Legal last name")
    ssn: str = Field(..., description="9-digit SSN stored masked as XXX-XX-1234")
    email: Optional[str] = Field(None, description="Optional email address")
    phone: Optional[str] = Field(None, description="Optional phone number")
    home_address: Address = Field(..., description="Home address determining state income tax")
    work_email: Optional[str] = Field(None, description="Optional onboarding contact email")
    onboarding_status: str = Field("admin_onboarding_incomplete", description="Gusto employee onboarding status")
    payment_method: str = Field("Check", description="Direct Deposit or Check")
    employee_bank_account: Optional[EmployeeBankAccount] = Field(None, description="Bank account for direct deposit")
    terminated: bool = Field(False, description="True once the employee is terminated")
    termination_date: Optional[str] = Field(None, description="Date services ended")
    w4: W4Elections = Field(default_factory=W4Elections, description="Federal withholding elections")
    state_w4: Optional[Dict[str, float]] = Field(None, description="State withholding elections")
    pto_balances: Dict[str, float] = Field(
        default_factory=lambda: {"Vacation Hours": 0.0, "Sick Hours": 0.0, "Holiday Hours": 0.0},
        description="Computed PTO balances",
    )
    year_to_date: YearToDate = Field(default_factory=YearToDate, description="Computed wage bases and withholding")
    deductions: List["EmployeeDeductionLine"] = Field(default_factory=list, description="Payroll deductions")
    benefits: List["BenefitLine"] = Field(default_factory=list, description="Company benefits")
    child_support_garnishment: float = Field(0, ge=0, description="Per-period child support garnishment amount")
    pay_schedule_uuid: Optional[str] = Field(None, description="Assigned pay schedule")
    version: str = Field(..., description="Optimistic concurrency token")
    created_at: str = Field(..., description="ISO 8601 creation timestamp")


class Job(BaseModel):
    """Employment record owning compensations."""

    uuid: str = Field(..., description="Job UUID")
    employee_uuid: str = Field(..., description="Owning employee UUID")
    title: str = Field(..., description="Job title")
    hire_date: str = Field(..., description="Hire date")
    two_percent_shareholder: bool = Field(False, description="True for a 2% S-corp shareholder")
    state_worker_comp_code: Optional[str] = Field(None, description="Optional workers compensation code")


class Compensation(BaseModel):
    """Pay rate attached to a job."""

    uuid: str = Field(..., description="Compensation UUID")
    job_uuid: str = Field(..., description="Parent job UUID")
    rate: float = Field(..., gt=0, description="Pay rate")
    payment_unit: str = Field(..., description="Hour, Salary, Commission, or Piecework")
    flsa_status: str = Field("Nonexempt", description="Exempt or Nonexempt")
    adjustments: float = Field(0, ge=0, description="Fixed-dollar adjustment")
    effective_date: str = Field(..., description="Date the rate takes effect")


class PaySchedule(BaseModel):
    """Defines the pay cadence; payrolls are auto-generated from it."""

    uuid: str = Field(..., description="Pay schedule UUID")
    company_uuid: str = Field(..., description="Owning company UUID")
    version: str = Field(..., description="Concurrency token")
    frequency: str = Field(..., description="Every week, Every other week, Twice per month, or Monthly")
    anchor_pay_date: str = Field(..., description="First pay date")
    anchor_end_of_pay_period: str = Field(..., description="End of the first pay period")
    day_1: Optional[int] = Field(None, description="First pay day for Twice per month")
    day_2: Optional[int] = Field(None, description="Second pay day for Twice per month")
    custom_name: Optional[str] = Field(None, description="Optional display name")
    auto_payroll: bool = Field(True, description="Auto-submit payroll at the deadline when true")
    employee_uuids: List[str] = Field(default_factory=list, description="Employees assigned to this schedule")
    next_period_start: str = Field("", description="Cursor: next period start")
    next_period_end: str = Field("", description="Cursor: next period end")
    next_check_date: str = Field("", description="Cursor: next check date")


class PayPeriodInfo(BaseModel):
    """Read-only pay period embedded in a payroll."""

    start_date: str = Field(..., description="Period start date")
    end_date: str = Field(..., description="Period end date")
    pay_schedule_uuid: str = Field(..., description="Owning pay schedule")


class PayPeriod(BaseModel):
    """The time window a payroll covers."""

    uuid: str = Field(..., description="Pay period UUID")
    company_uuid: str = Field(..., description="Owning company UUID")
    start_date: str = Field(..., description="Period start date")
    end_date: str = Field(..., description="Period end date")
    pay_schedule_uuid: str = Field(..., description="Owning pay schedule")
    check_date: str = Field(..., description="Pay date")
    payroll_type: str = Field("regular", description="regular or transition/off_cycle")


class FixedCompensation(BaseModel):
    """Fixed-dollar payroll line (Bonus, Commission, tips, corrections)."""

    name: str = Field(..., description="Fixed compensation type name")
    amount: float = Field(0, ge=0, description="Dollar amount")


class HourlyCompensation(BaseModel):
    """Hourly earnings line."""

    name: str = Field(..., description="Regular Hours, Overtime, or Double overtime")
    hours: float = Field(0, ge=0, description="Hours worked")
    job_uuid: str = Field("", description="Owning job")
    compensation_multiplier: float = Field(1, ge=0, description="1, 1.5, or 2")
    flsa_status: str = Field("Nonexempt", description="Exempt or Nonexempt")


class PaidTimeOffLine(BaseModel):
    """PTO usage line."""

    name: str = Field(..., description="Vacation Hours, Sick Hours, or Holiday Hours")
    hours: float = Field(0, ge=0, description="Hours used")


class EmployeeTaxLine(BaseModel):
    """One aggregated tax line."""

    tax_name: str = Field(..., description="Tax name")
    amount: float = Field(0, ge=0, description="Tax amount")
    employer: bool = Field(False, description="True when paid by the employer")
    employee: bool = Field(True, description="True when withheld from the employee")


class EmployeeDeductionLine(BaseModel):
    """One employee deduction line."""

    name: str = Field(..., description="Deduction name")
    amount: float = Field(0, ge=0, description="Dollar or percent amount")
    type: str = Field("Fixed", description="Fixed or Percent")


class BenefitLine(BaseModel):
    """One company benefit line."""

    name: str = Field(..., description="Benefit name")
    employee_deduction: float = Field(0, ge=0, description="Employee-paid portion")
    company_contribution: float = Field(0, ge=0, description="Company-paid portion")


class EmployeeCompensation(BaseModel):
    """Per-employee payroll line."""

    employee_uuid: str = Field(..., description="Employee on this payroll line")
    version: str = Field(..., description="Per-line concurrency token")
    excluded: bool = Field(False, description="True means the employee receives nothing")
    payment_method: str = Field("Check", description="Direct Deposit or Check")
    fixed_compensations: List[FixedCompensation] = Field(default_factory=list, description="Fixed amounts")
    hourly_compensations: List[HourlyCompensation] = Field(default_factory=list, description="Hourly lines")
    paid_time_off: List[PaidTimeOffLine] = Field(default_factory=list, description="PTO lines")
    gross_pay: float = Field(0, ge=0, description="Computed gross pay")
    net_pay: float = Field(0, ge=0, description="Computed take-home pay")
    employee_taxes: List[EmployeeTaxLine] = Field(default_factory=list, description="Tax lines")
    employee_deductions: List[EmployeeDeductionLine] = Field(default_factory=list, description="Deduction lines")
    benefits: List[BenefitLine] = Field(default_factory=list, description="Benefit lines")
    reimbursements: float = Field(0, ge=0, description="Reimbursement amount")
    child_support_garnishment: float = Field(0, ge=0, description="Garnishment withheld")


class PayrollTotals(BaseModel):
    """Computed payroll totals."""

    gross_pay: float = Field(0, ge=0, description="Total gross pay")
    net_pay: float = Field(0, ge=0, description="Total net pay")
    employee_taxes: float = Field(0, ge=0, description="Total employee taxes")
    employer_taxes: float = Field(0, ge=0, description="Total employer taxes")
    reimbursements: float = Field(0, ge=0, description="Total reimbursements")
    child_support_garnishment: float = Field(0, ge=0, description="Total child support garnishment")
    taxes: List[EmployeeTaxLine] = Field(default_factory=list, description="Aggregated tax lines")


class PayrollStatusMeta(BaseModel):
    """Computed payroll status metadata."""

    cancellable: bool = Field(False, description="True while the processed payroll can still be canceled")
    expected_check_date: str = Field("", description="Expected check date")
    initial_check_date: str = Field("", description="Initial check date")
    expected_debit_time: str = Field("", description="Expected debit time")
    payroll_late: bool = Field(False, description="True when the deadline was missed")
    initial_debit_cutoff_time: str = Field("", description="Initial debit cutoff time")


class Payroll(BaseModel):
    """One payroll run; the central state machine."""

    payroll_uuid: str = Field(..., description="Payroll UUID")
    company_uuid: str = Field(..., description="Owning company UUID")
    payroll_deadline: str = Field(..., description="ISO 8601 debit cutoff datetime")
    check_date: str = Field(..., description="Employee pay date")
    pay_period: PayPeriodInfo = Field(..., description="Read-only period")
    processed: bool = Field(False, description="True once submitted")
    processed_date: Optional[str] = Field(None, description="When the payroll was submitted")
    calculated_at: Optional[str] = Field(None, description="Set when calculation completes")
    payroll_status_meta: PayrollStatusMeta = Field(default_factory=PayrollStatusMeta, description="Computed status metadata")
    off_cycle_reason: Optional[str] = Field(None, description="Transition from old pay schedule, New hire, Termination, etc.")
    submission_blockers: List[str] = Field(default_factory=list, description="Blockers surfaced after calculation")
    totals: Optional[PayrollTotals] = Field(None, description="Computed after calculation")
    employee_compensations: List[EmployeeCompensation] = Field(default_factory=list, description="Per-employee lines")
    version: str = Field(..., description="Concurrency token, bumped on every prepare/update")
    skipped: bool = Field(False, description="True when the off-cycle payroll is skipped")
    skip_reason: Optional[str] = Field(None, description="Optional skip reason")
    payroll_type: str = Field("regular", description="regular or off_cycle")
    terminated_employee_uuid: Optional[str] = Field(None, description="Employee covered by a termination payroll")
    deposit_penalty_applied: bool = Field(False, description="Internal marker to avoid double deposit penalties")


class PayStubEarning(BaseModel):
    """One earnings line on a pay stub."""

    name: str = Field(..., description="Earnings name")
    hours: float = Field(0, ge=0, description="Hours")
    amount: float = Field(0, ge=0, description="Dollar amount")


class PayStubTax(BaseModel):
    """One tax line on a pay stub."""

    name: str = Field(..., description="Tax name")
    amount: float = Field(0, ge=0, description="Tax amount")


class PayStubDeduction(BaseModel):
    """One deduction line on a pay stub."""

    name: str = Field(..., description="Deduction name")
    amount: float = Field(0, ge=0, description="Deduction amount")


class PayStub(BaseModel):
    """Per-employee breakdown of a processed payroll."""

    uuid: str = Field(..., description="Pay stub UUID")
    payroll_uuid: str = Field(..., description="Payroll UUID")
    employee_uuid: str = Field(..., description="Employee UUID")
    check_date: str = Field(..., description="Pay date")
    gross_pay: float = Field(0, ge=0, description="Gross pay")
    net_pay: float = Field(0, ge=0, description="Net pay")
    total_taxes: float = Field(0, ge=0, description="Total taxes withheld")
    total_deductions: float = Field(0, ge=0, description="Total deductions")
    earnings: List[PayStubEarning] = Field(default_factory=list, description="Earnings lines")
    taxes: List[PayStubTax] = Field(default_factory=list, description="Tax lines")
    employee_deductions: List[PayStubDeduction] = Field(default_factory=list, description="Deduction lines")
    additional_earnings: List[PayStubEarning] = Field(default_factory=list, description="Additional earnings")
    reimbursements: List[PayStubDeduction] = Field(default_factory=list, description="Reimbursement lines")


class Contractor(BaseModel):
    """A 1099-NEC worker; no tax withholding."""

    uuid: str = Field(..., description="Contractor UUID")
    company_uuid: str = Field(..., description="Owning company UUID")
    type: str = Field("Individual", description="Individual or Business")
    wage_type: str = Field("Hourly", description="Hourly or Fixed")
    hourly_rate: Optional[float] = Field(None, ge=0, description="Hourly rate for Hourly contractors")
    fixed_amount: Optional[float] = Field(None, ge=0, description="Fixed pay for Fixed contractors")
    business_name: Optional[str] = Field(None, description="Business name for Business contractors")
    address: Address = Field(..., description="Contractor address")
    email: Optional[str] = Field(None, description="Optional email")


class ContractorPayment(BaseModel):
    """One contractor payment."""

    uuid: str = Field(..., description="Payment UUID")
    contractor_uuid: str = Field(..., description="Contractor UUID")
    wage_type: str = Field("Hourly", description="Hourly or Fixed")
    wage: float = Field(0, ge=0, description="Base wage for Fixed payments")
    bonus: float = Field(0, ge=0, description="Bonus amount")
    reimbursement: float = Field(0, ge=0, description="Reimbursement amount")
    hours: float = Field(0, ge=0, description="Hours worked for Hourly payments")
    hourly_rate: Optional[float] = Field(None, ge=0, description="Hourly rate for Hourly payments")
    wage_total: float = Field(0, ge=0, description="Computed hours*rate+bonus or wage+bonus")
    payment_method: str = Field("Check", description="Direct Deposit or Check")
    status: str = Field("Unfunded", description="Unfunded or Funded")
    check_date: str = Field("", description="Payment date")
    debit_date: str = Field("", description="Bank debit date")
    may_cancel: bool = Field(True, description="Whether this payment can still be canceled")
    invoice_number: Optional[str] = Field(None, description="Optional invoice number")
    memo: Optional[str] = Field(None, description="Optional memo")


class ContractorPaymentGroup(BaseModel):
    """A batch of contractor payments."""

    uuid: str = Field(..., description="Group UUID")
    company_uuid: str = Field(..., description="Owning company UUID")
    check_date: str = Field(..., description="Payment date")
    debit_date: str = Field(..., description="Bank debit date")
    status: str = Field("Unfunded", description="Unfunded or Funded")
    creation_token: Optional[str] = Field(None, description="Idempotency token")
    contractor_payments: List[ContractorPayment] = Field(default_factory=list, description="Payments in the group")
    canceled: bool = Field(False, description="True once canceled")


class TaxFiling(BaseModel):
    """Compliance artifact (941, 940, W-2, W-3)."""

    uuid: str = Field(..., description="Tax filing UUID")
    company_uuid: str = Field(..., description="Owning company UUID")
    form_type: str = Field(..., description="941, 940, W-2, or W-3")
    period: str = Field(..., description="Quarter or year covered")
    status: str = Field("not_started", description="not_started, in_progress, blocked, accepted, not_required, or failed")
    due_date: str = Field(..., description="Filing due date")
    total_tax: float = Field(0, ge=0, description="Total tax reported on the filing")
    filed_at: Optional[str] = Field(None, description="When the filing was accepted")
    penalty: float = Field(0, ge=0, description="Accrued penalty, if any")


class ReceiptTotals(BaseModel):
    """Payroll receipt ACH totals."""

    total_ach_debit: float = Field(0, ge=0, description="Total ACH debit")
    tax_debit: float = Field(0, ge=0, description="Tax portion of the debit")
    net_pay_debit: float = Field(0, ge=0, description="Net pay portion of the debit")
    reimbursement_debit: float = Field(0, ge=0, description="Reimbursement portion of the debit")
    child_support_garnishment_debit: float = Field(0, ge=0, description="Garnishment portion of the debit")


class TaxAgencyLine(BaseModel):
    """One tax agency line on a receipt."""

    agency: str = Field(..., description="Agency name")
    name: str = Field(..., description="Tax name")
    amount: float = Field(0, ge=0, description="Tax amount")


class ReceiptEmployeeLine(BaseModel):
    """One per-employee receipt line."""

    employee_uuid: str = Field(..., description="Employee UUID")
    net_pay: float = Field(0, ge=0, description="Net pay")
    reimbursements: float = Field(0, ge=0, description="Reimbursements")
    child_support_garnishment: float = Field(0, ge=0, description="Garnishment")
    taxes: float = Field(0, ge=0, description="Employee taxes")


class LicenseeInfo(BaseModel):
    """Licensee information on a receipt."""

    name: str = Field("Gusto", description="Licensee name")
    license_text: str = Field("...", description="License text")
    urls: Dict[str, str] = Field(
        default_factory=lambda: {
            "license": "...",
            "right_to_refund": "...",
            "liability_of_license": "...",
        },
        description="License URLs",
    )


class PayrollReceipt(BaseModel):
    """Receipt artifact for a processed payroll."""

    receipt_uuid: str = Field(..., description="Receipt UUID")
    name_of_sender: str = Field(..., description="Sending company identifier")
    name_of_recipient: str = Field("Payroll Recipients", description="Recipient name")
    recipient_notice: str = Field(
        "Payroll recipients include the employees listed below plus the tax agencies for the taxes listed below.",
        description="Recipient notice",
    )
    debit_date: str = Field(..., description="Bank debit date")
    totals: ReceiptTotals = Field(default_factory=ReceiptTotals, description="ACH totals")
    taxes: List[TaxAgencyLine] = Field(default_factory=list, description="Tax agency lines")
    employee_compensations: List[ReceiptEmployeeLine] = Field(default_factory=list, description="Per-employee lines")
    licensee: LicenseeInfo = Field(default_factory=LicenseeInfo, description="Licensee info")


class PayrollDeskState(BaseModel):
    """Top-level scenario model holding the complete payroll environment state."""

    current_time: str = Field(default="2026-01-01T00:00:00Z", description="Current simulation time (ISO 8601)")
    next_sequence: int = Field(default=1, ge=1, description="Deterministic ID counter")
    companies: Dict[str, Company] = Field(default_factory=dict, description="Companies keyed by UUID")
    employees: Dict[str, Employee] = Field(default_factory=dict, description="Employees keyed by UUID")
    locations: Dict[str, Location] = Field(default_factory=dict, description="Locations keyed by UUID")
    jobs: Dict[str, Job] = Field(default_factory=dict, description="Jobs keyed by UUID")
    compensations: Dict[str, Compensation] = Field(default_factory=dict, description="Compensations keyed by UUID")
    pay_schedules: Dict[str, PaySchedule] = Field(default_factory=dict, description="Pay schedules keyed by UUID")
    pay_periods: Dict[str, PayPeriod] = Field(default_factory=dict, description="Pay periods keyed by UUID")
    payrolls: Dict[str, Payroll] = Field(default_factory=dict, description="Payrolls keyed by UUID")
    pay_stubs: Dict[str, PayStub] = Field(default_factory=dict, description="Pay stubs keyed by UUID")
    contractors: Dict[str, Contractor] = Field(default_factory=dict, description="Contractors keyed by UUID")
    contractor_payment_groups: Dict[str, ContractorPaymentGroup] = Field(default_factory=dict, description="Contractor payment groups keyed by UUID")
    tax_filings: Dict[str, TaxFiling] = Field(default_factory=dict, description="Tax filings keyed by UUID")


DATABASE_SCHEMA = [
    Address,
    W4Elections,
    EmployeeBankAccount,
    BankAccount,
    YearToDate,
    Location,
    Company,
    Employee,
    Job,
    Compensation,
    PaySchedule,
    PayPeriodInfo,
    PayPeriod,
    FixedCompensation,
    HourlyCompensation,
    PaidTimeOffLine,
    EmployeeTaxLine,
    EmployeeDeductionLine,
    BenefitLine,
    EmployeeCompensation,
    PayrollTotals,
    PayrollStatusMeta,
    Payroll,
    PayStubEarning,
    PayStubTax,
    PayStubDeduction,
    PayStub,
    Contractor,
    ContractorPayment,
    ContractorPaymentGroup,
    TaxFiling,
    ReceiptTotals,
    TaxAgencyLine,
    ReceiptEmployeeLine,
    LicenseeInfo,
    PayrollReceipt,
    PayrollDeskState,
]

# Resolve forward references used by Employee (the deduction/benefit line models
# are defined later in this module).
Employee.model_rebuild()


# ---------------------------------------------------------------------------
# Environment class
# ---------------------------------------------------------------------------

class PayrollDesk:
    """US employer payroll and compliance platform (Gusto Embedded Payroll)."""

    def __init__(self, config: dict):
        self.config = PayrollDeskState(**config)
        if not self.config.companies:
            self._seed_default_company()

    def _seed_default_company(self):
        """Seed one company plus the reference roster when state is empty.

        The sketch has no company_create tool, so the environment ships with a
        default employer and the ten seed employees so payrolls can be run
        immediately. Everything is deterministic (counter-derived UUIDs).
        """
        company_uuid = self._new_uuid("seed-company")
        company = Company(
            uuid=company_uuid,
            legal_name="Demo Cafe LLC",
            name="Demo Cafe",
            ein="12-3456789",
            version=self._new_version("seed-company"),
            address=Address(street_1="1 Market St", city="San Francisco", state="CA", zip="94105"),
            filing_state="CA",
            bank_account=BankAccount(
                uuid=self._new_uuid("seed-bank"),
                name="Demo Cafe Operating",
                routing_number="021000021",
                account_number="XXXXXXXX6789",
                account_type="Checking",
                balance=500000.0,
            ),
            cash_balance=500000.0,
        )
        location = Location(
            uuid=self._new_uuid("seed-location"),
            company_uuid=company_uuid,
            version=self._new_version("seed-location"),
            street_1="1 Market St",
            city="San Francisco",
            state="CA",
            zip="94105",
            phone_number="(415) 555-0100",
            mailing_address=True,
            filing_address=True,
        )
        company.locations.append(location)
        self.config.locations[location.uuid] = location
        self.config.companies[company_uuid] = company

        rows = [
            # first, last, title, rate, unit, flsa, state, city, zip, payment, w4, deps, extra, multiple_jobs
            ("Ava", "Nguyen", "Barista", 18.00, "Hour", "Nonexempt", "CA", "San Francisco", "94105", "Direct Deposit", "Single", 0.0, 0.0, False),
            ("Marcus", "Reed", "Line Cook", 22.00, "Hour", "Nonexempt", "CA", "San Francisco", "94105", "Direct Deposit", "Single", 500.0, 0.0, False),
            ("Priya", "Patel", "Sous Chef", 65000.0, "Salary", "Exempt", "NY", "New York", "10001", "Check", "Married Filing Jointly", 0.0, 0.0, False),
            ("Diego", "Fernandez", "Server", 15.00, "Hour", "Nonexempt", "NY", "New York", "10001", "Direct Deposit", "Single", 0.0, 20.0, False),
            ("Lena", "Kowalski", "Host", 16.50, "Hour", "Nonexempt", "TX", "Austin", "78701", "Direct Deposit", "Single", 0.0, 0.0, False),
            ("Samuel", "Osei", "Dishwasher", 15.50, "Hour", "Nonexempt", "TX", "Austin", "78701", "Check", "Single", 2000.0, 0.0, False),
            ("Grace", "Liu", "Pastry Chef", 72000.0, "Salary", "Exempt", "FL", "Miami", "33101", "Direct Deposit", "Head of Household", 2000.0, 0.0, False),
            ("Omar", "Haddad", "Delivery Driver", 19.00, "Hour", "Nonexempt", "FL", "Miami", "33101", "Direct Deposit", "Married Filing Jointly", 0.0, 0.0, True),
            ("Nina", "Rossi", "Manager", 88000.0, "Salary", "Exempt", "NJ", "Newark", "07102", "Direct Deposit", "Single", 0.0, 0.0, False),
            ("Tom", "Bradley", "Part-time Cashier", 14.00, "Hour", "Nonexempt", "CA", "San Francisco", "94105", "Check", "Single", 0.0, 0.0, False),
        ]
        for idx, (first, last, title, rate, unit, flsa, state, city, zip_code, payment, filing_status, deps, extra, multiple_jobs) in enumerate(rows, start=1):
            emp_uuid = self._new_uuid(f"seed-employee-{idx}")
            home = Address(street_1=f"{100 + idx} Main St", city=city, state=state, zip=zip_code)
            bank = None
            if payment == "Direct Deposit":
                bank = EmployeeBankAccount(
                    name=f"{first} {last}",
                    routing_number="021000021",
                    account_number=f"0000000{idx:03d}",
                    account_type="Checking",
                )
            employee = Employee(
                uuid=emp_uuid,
                company_uuid=company_uuid,
                first_name=first,
                last_name=last,
                ssn=self._mask_ssn(f"123-45-{idx:04d}"),
                email=f"{first.lower()}.{last.lower()}@example.com",
                home_address=home,
                onboarding_status="onboarding_completed",
                payment_method=payment,
                employee_bank_account=bank,
                w4=W4Elections(
                    filing_status=filing_status,
                    multiple_jobs=bool(multiple_jobs),
                    dependents_amount=deps,
                    other_income=0.0,
                    deductions=0.0,
                    extra_withholding=extra,
                ),
                version=self._new_version(f"seed-employee-{idx}"),
                created_at=self.config.current_time,
            )
            self.config.employees[emp_uuid] = employee
            job = Job(
                uuid=self._new_uuid(f"seed-job-{idx}"),
                employee_uuid=emp_uuid,
                title=title,
                hire_date="2025-06-01",
            )
            self.config.jobs[job.uuid] = job
            compensation = Compensation(
                uuid=self._new_uuid(f"seed-comp-{idx}"),
                job_uuid=job.uuid,
                rate=rate,
                payment_unit=unit,
                flsa_status=flsa,
                effective_date="2025-06-01",
            )
            self.config.compensations[compensation.uuid] = compensation

    # ------------------------------------------------------------------
    # Deterministic ID / date helpers
    # ------------------------------------------------------------------

    def _new_uuid(self, seed: str = "") -> str:
        n = self.config.next_sequence
        self.config.next_sequence += 1
        h = hashlib.md5(f"{seed}:{n}:payrolldesk".encode("utf-8")).hexdigest()
        return f"{h[0:8]}-{h[8:12]}-{h[12:16]}-{h[16:20]}-{h[20:32]}"

    def _new_version(self, seed: str = "") -> str:
        n = self.config.next_sequence
        self.config.next_sequence += 1
        return hashlib.sha1(f"{seed}:{n}:version".encode("utf-8")).hexdigest()

    @staticmethod
    def _parse_dt(value: str) -> datetime:
        return datetime.strptime(value, "%Y-%m-%dT%H:%M:%SZ")

    @staticmethod
    def _parse_date(value: str) -> date:
        return datetime.strptime(value, "%Y-%m-%d").date()

    @staticmethod
    def _fmt_date(d: date) -> str:
        return d.strftime("%Y-%m-%d")

    @staticmethod
    def _fmt_dt(dt: datetime) -> str:
        return dt.strftime("%Y-%m-%dT%H:%M:%SZ")

    def _now(self) -> datetime:
        return self._parse_dt(self.config.current_time)

    @staticmethod
    def _last_day(year: int, month: int) -> date:
        if month == 12:
            return date(year, 12, 31)
        return date(year, month + 1, 1) - timedelta(days=1)

    @staticmethod
    def _shift_month(d: date, months: int) -> date:
        total = d.year * 12 + (d.month - 1) + months
        y = total // 12
        m = total % 12 + 1
        day = min(d.day, PayrollDesk._last_day(y, m).day)
        return date(y, m, day)

    @staticmethod
    def _error(category: str, message: Optional[str] = None) -> dict:
        return {
            "errors": [
                {
                    "error_key": "request",
                    "category": category,
                    "message": message or ERROR_MESSAGES.get(category, "An error occurred."),
                }
            ]
        }

    @staticmethod
    def _periods_per_year(frequency: str) -> float:
        return {"Every week": 52.0, "Every other week": 26.0, "Twice per month": 24.0, "Monthly": 12.0}.get(
            frequency, 26.0
        )

    @staticmethod
    def _standard_hours(frequency: str) -> float:
        return {
            "Every week": 40.0,
            "Every other week": 80.0,
            "Twice per month": 86.67,
            "Monthly": 173.33,
        }.get(frequency, 80.0)

    def _deadline_for(self, check_date: date) -> str:
        dt = datetime.combine(check_date - timedelta(days=4), time(20, 0))
        return dt.strftime("%Y-%m-%dT%H:%M:%SZ")

    @staticmethod
    def _valid_ssn(ssn: str) -> bool:
        return bool(re.fullmatch(r"\d{3}-?\d{2}-?\d{4}", ssn or ""))

    @staticmethod
    def _mask_ssn(ssn: str) -> str:
        digits = re.sub(r"\D", "", ssn)
        return f"XXX-XX-{digits[-4:]}"

    @staticmethod
    def _mask_account(account_number: str) -> str:
        digits = re.sub(r"\D", "", account_number or "")
        return f"XXXXXXXX{digits[-4:]}"

    @staticmethod
    def _valid_state(state: str) -> bool:
        return bool(state) and len(state) == 2 and state.isalpha() and state.isupper()

    @staticmethod
    def _valid_zip(zip_code: str) -> bool:
        return bool(re.fullmatch(r"\d{5}(-\d{4})?", zip_code or ""))

    def _company_payrolls(self, company_uuid: str) -> List[Payroll]:
        return sorted(
            [p for p in self.config.payrolls.values() if p.company_uuid == company_uuid],
            key=lambda p: (p.check_date, p.payroll_uuid),
        )

    def _pending_termination_payroll(self, company_uuid: str) -> bool:
        for p in self.config.payrolls.values():
            if (
                p.company_uuid == company_uuid
                and p.off_cycle_reason == "Termination"
                and not p.processed
                and not p.skipped
            ):
                return True
        return False

    def _job_for_employee(self, employee_uuid: str) -> Optional[Job]:
        jobs = [j for j in self.config.jobs.values() if j.employee_uuid == employee_uuid]
        if not jobs:
            return None
        return sorted(jobs, key=lambda j: (j.hire_date, j.uuid))[0]

    def _active_compensation(self, employee: Employee, period_end: date) -> Optional[Compensation]:
        job = self._job_for_employee(employee.uuid)
        if not job:
            return None
        comps = [c for c in self.config.compensations.values() if c.job_uuid == job.uuid]
        if not comps:
            return None
        valid = [c for c in comps if self._parse_date(c.effective_date) <= period_end]
        if valid:
            return max(valid, key=lambda c: (self._parse_date(c.effective_date), c.uuid))
        return min(comps, key=lambda c: (self._parse_date(c.effective_date), c.uuid))

    def _status_meta(self, payroll: Payroll) -> PayrollStatusMeta:
        now = self._now()
        deadline = self._parse_dt(payroll.payroll_deadline)
        late = payroll.payroll_status_meta.payroll_late
        return PayrollStatusMeta(
            cancellable=bool(payroll.processed and now <= deadline),
            expected_check_date=payroll.check_date,
            initial_check_date=payroll.check_date,
            expected_debit_time=payroll.payroll_deadline,
            payroll_late=late,
            initial_debit_cutoff_time=payroll.payroll_deadline,
        )

    # ------------------------------------------------------------------
    # Pay schedule / period generation
    # ------------------------------------------------------------------

    def _period_bounds_from_anchor(self, frequency: str, anchor_end: str, day_1=None, day_2=None):
        end = self._parse_date(anchor_end)
        if frequency == "Every week":
            start = end - timedelta(days=6)
        elif frequency == "Every other week":
            start = end - timedelta(days=13)
        elif frequency == "Monthly":
            start = date(end.year, end.month, 1)
        elif frequency == "Twice per month":
            if day_1 and end.day == day_1:
                start = date(end.year, end.month, 1)
            else:
                start_day = min((day_1 + 1) if day_1 else 16, end.day)
                start = date(end.year, end.month, start_day)
        else:
            start = end - timedelta(days=6)
        return start, end

    def _next_period(self, schedule: PaySchedule, prev_start: date, prev_end: date, prev_check: date):
        freq = schedule.frequency
        if freq == "Every week":
            return prev_end + timedelta(days=1), prev_end + timedelta(days=7), prev_check + timedelta(days=7)
        if freq == "Every other week":
            return prev_end + timedelta(days=1), prev_end + timedelta(days=14), prev_check + timedelta(days=14)
        if freq == "Monthly":
            next_start = date(prev_end.year, prev_end.month, 1)
            next_start = self._shift_month(next_start, 1)
            next_end = self._last_day(next_start.year, next_start.month)
            next_check = self._shift_month(prev_check, 1)
            return next_start, next_end, next_check
        # Twice per month
        day_1 = schedule.day_1 or 15
        day_2 = schedule.day_2 or 28
        if prev_end.day == day_1:
            # first half ended; second half runs through end of month
            y, m = prev_end.year, prev_end.month
            next_end = self._last_day(y, m)
            next_start = date(y, m, min(day_1 + 1, next_end.day))
            next_check = date(y, m, min(day_2, next_end.day))
        else:
            y, m = prev_end.year, prev_end.month
            ny, nm = (y + 1, 1) if m == 12 else (y, m + 1)
            next_end = date(ny, nm, min(day_1, self._last_day(ny, nm).day))
            next_start = date(ny, nm, 1)
            next_check = next_end
        return next_start, next_end, next_check

    def _generate_period_and_payroll(self, schedule: PaySchedule) -> Payroll:
        start = self._parse_date(schedule.next_period_start)
        end = self._parse_date(schedule.next_period_end)
        check = self._parse_date(schedule.next_check_date)
        deadline = self._deadline_for(check)
        period = PayPeriod(
            uuid=self._new_uuid(f"period-{schedule.uuid}"),
            company_uuid=schedule.company_uuid,
            start_date=self._fmt_date(start),
            end_date=self._fmt_date(end),
            pay_schedule_uuid=schedule.uuid,
            check_date=self._fmt_date(check),
            payroll_type="regular",
        )
        self.config.pay_periods[period.uuid] = period
        payroll = Payroll(
            payroll_uuid=self._new_uuid(f"payroll-{schedule.uuid}"),
            company_uuid=schedule.company_uuid,
            payroll_deadline=deadline,
            check_date=self._fmt_date(check),
            pay_period=PayPeriodInfo(
                start_date=self._fmt_date(start),
                end_date=self._fmt_date(end),
                pay_schedule_uuid=schedule.uuid,
            ),
            version=self._new_version(f"payroll-{schedule.uuid}"),
            payroll_type="regular",
        )
        payroll.payroll_status_meta = self._status_meta(payroll)
        self.config.payrolls[payroll.payroll_uuid] = payroll
        ns, ne, nc = self._next_period(schedule, start, end, check)
        schedule.next_period_start = self._fmt_date(ns)
        schedule.next_period_end = self._fmt_date(ne)
        schedule.next_check_date = self._fmt_date(nc)
        return payroll

    def _generate_upcoming_payrolls(self):
        horizon = self._now() + timedelta(days=14)
        for sched_uuid in sorted(self.config.pay_schedules):
            sched = self.config.pay_schedules[sched_uuid]
            while sched.next_check_date and self._parse_date(sched.next_check_date) <= horizon.date():
                self._generate_period_and_payroll(sched)

    def _generate_transition_payroll(self, schedule: PaySchedule, new_start: date, new_check: date) -> Optional[Payroll]:
        old_ends = [
            self._parse_date(p.end_date)
            for p in self.config.pay_periods.values()
            if p.pay_schedule_uuid == schedule.uuid
        ]
        old_last_end = max(old_ends) if old_ends else self._parse_date(schedule.anchor_end_of_pay_period)
        trans_start = old_last_end + timedelta(days=1)
        trans_end = new_start - timedelta(days=1)
        if trans_end < trans_start:
            return None
        deadline = self._deadline_for(new_check)
        period = PayPeriod(
            uuid=self._new_uuid(f"transition-period-{schedule.uuid}"),
            company_uuid=schedule.company_uuid,
            start_date=self._fmt_date(trans_start),
            end_date=self._fmt_date(trans_end),
            pay_schedule_uuid=schedule.uuid,
            check_date=self._fmt_date(new_check),
            payroll_type="off_cycle",
        )
        self.config.pay_periods[period.uuid] = period
        payroll = Payroll(
            payroll_uuid=self._new_uuid(f"transition-payroll-{schedule.uuid}"),
            company_uuid=schedule.company_uuid,
            payroll_deadline=deadline,
            check_date=self._fmt_date(new_check),
            pay_period=PayPeriodInfo(
                start_date=self._fmt_date(trans_start),
                end_date=self._fmt_date(trans_end),
                pay_schedule_uuid=schedule.uuid,
            ),
            off_cycle_reason="Transition from old pay schedule",
            version=self._new_version(f"transition-{schedule.uuid}"),
            payroll_type="off_cycle",
        )
        payroll.payroll_status_meta = self._status_meta(payroll)
        self.config.payrolls[payroll.payroll_uuid] = payroll
        return payroll

    def _apply_schedule_change(self, schedule: PaySchedule, fields: dict) -> PaySchedule:
        new_freq = fields.get("frequency", schedule.frequency)
        new_anchor_end = fields.get("anchor_end_of_pay_period", schedule.anchor_end_of_pay_period)
        new_anchor_pay = fields.get("anchor_pay_date", schedule.anchor_pay_date)
        day_1 = fields.get("day_1", schedule.day_1)
        day_2 = fields.get("day_2", schedule.day_2)
        if new_freq not in FREQUENCIES:
            raise ValueError("invalid_frequency")
        if new_freq == "Twice per month" and (day_1 is None or day_2 is None):
            raise ValueError("missing_days")
        new_start, new_end = self._period_bounds_from_anchor(new_freq, new_anchor_end, day_1, day_2)
        # Remove superseded unprocessed regular payrolls for this schedule.
        remove = []
        for p in self.config.payrolls.values():
            if (
                p.company_uuid == schedule.company_uuid
                and p.pay_period.pay_schedule_uuid == schedule.uuid
                and p.payroll_type == "regular"
                and not p.processed
                and not p.skipped
                and self._parse_date(p.pay_period.end_date) >= new_start
            ):
                remove.append(p.payroll_uuid)
        for rid in remove:
            self.config.payrolls.pop(rid, None)
        self._generate_transition_payroll(schedule, new_start, self._parse_date(new_anchor_pay))
        schedule.frequency = new_freq
        schedule.anchor_pay_date = new_anchor_pay
        schedule.anchor_end_of_pay_period = new_anchor_end
        schedule.day_1 = day_1
        schedule.day_2 = day_2
        if "custom_name" in fields:
            schedule.custom_name = fields.get("custom_name")
        if "auto_payroll" in fields:
            schedule.auto_payroll = bool(fields.get("auto_payroll"))
        schedule.version = self._new_version(f"schedule-{schedule.uuid}")
        schedule.next_period_start = self._fmt_date(new_start)
        schedule.next_period_end = self._fmt_date(new_end)
        schedule.next_check_date = new_anchor_pay
        self._generate_period_and_payroll(schedule)
        return schedule

    # ------------------------------------------------------------------
    # Payroll employee-compensation helpers
    # ------------------------------------------------------------------

    def _payroll_employees(self, payroll: Payroll) -> List[Employee]:
        if payroll.terminated_employee_uuid:
            emp = self.config.employees.get(payroll.terminated_employee_uuid)
            return [emp] if emp else []
        sched = self.config.pay_schedules.get(payroll.pay_period.pay_schedule_uuid)
        uuids = sched.employee_uuids if sched else []
        return [e for e in (self.config.employees.get(u) for u in uuids) if e and not e.terminated]

    def _make_compensation_line(self, employee: Employee, payroll: Payroll) -> EmployeeCompensation:
        sched = self.config.pay_schedules.get(payroll.pay_period.pay_schedule_uuid)
        freq = sched.frequency if sched else "Every other week"
        line = EmployeeCompensation(
            employee_uuid=employee.uuid,
            version=self._new_version(f"comp-{employee.uuid}"),
            payment_method=employee.payment_method or "Check",
            employee_deductions=[EmployeeDeductionLine(**d.model_dump()) for d in employee.deductions],
            benefits=[BenefitLine(**b.model_dump()) for b in employee.benefits],
        )
        comp = self._active_compensation(employee, self._parse_date(payroll.pay_period.end_date))
        job = self._job_for_employee(employee.uuid)
        job_uuid = job.uuid if job else ""
        if comp:
            flsa = comp.flsa_status
            std_hours = self._standard_hours(freq)
            if flsa == "Nonexempt":
                line.hourly_compensations = [
                    HourlyCompensation(name="Regular Hours", hours=std_hours, job_uuid=job_uuid, compensation_multiplier=1, flsa_status="Nonexempt"),
                    HourlyCompensation(name="Overtime", hours=0.0, job_uuid=job_uuid, compensation_multiplier=1.5, flsa_status="Nonexempt"),
                    HourlyCompensation(name="Double overtime", hours=0.0, job_uuid=job_uuid, compensation_multiplier=2.0, flsa_status="Nonexempt"),
                ]
            else:
                line.hourly_compensations = [
                    HourlyCompensation(name="Regular Hours", hours=std_hours, job_uuid=job_uuid, compensation_multiplier=1, flsa_status="Exempt"),
                ]
        line.paid_time_off = [
            PaidTimeOffLine(name="Vacation Hours", hours=0.0),
            PaidTimeOffLine(name="Sick Hours", hours=0.0),
            PaidTimeOffLine(name="Holiday Hours", hours=0.0),
        ]
        return line

    def _populate_employee_compensations(self, payroll: Payroll):
        if payroll.employee_compensations:
            return
        for employee in self._payroll_employees(payroll):
            payroll.employee_compensations.append(self._make_compensation_line(employee, payroll))

    def _bracket_tax(self, annual_taxable: float, brackets) -> float:
        tax = 0.0
        prev_limit = 0.0
        for rate, limit in brackets:
            if limit is None:
                tax += (annual_taxable - prev_limit) * rate
                break
            if annual_taxable > limit:
                tax += (limit - prev_limit) * rate
                prev_limit = limit
            else:
                tax += (annual_taxable - prev_limit) * rate
                break
        return tax

    def _calculate_employee_line(self, payroll: Payroll, line: EmployeeCompensation, employee: Employee, company: Company):
        sched = self.config.pay_schedules.get(payroll.pay_period.pay_schedule_uuid)
        freq = sched.frequency if sched else "Every other week"
        periods = self._periods_per_year(freq)
        comp = self._active_compensation(employee, self._parse_date(payroll.pay_period.end_date))
        supplemental = round(sum(fc.amount for fc in line.fixed_compensations), 2)
        gross = 0.0
        if comp:
            rate = comp.rate
            if comp.payment_unit == "Hour":
                for hc in line.hourly_compensations:
                    gross += hc.hours * rate * hc.compensation_multiplier
                for pto in line.paid_time_off:
                    gross += pto.hours * rate
            elif comp.payment_unit == "Salary":
                gross += rate / periods
            gross += comp.adjustments
        gross = round(gross + supplemental, 2)

        ytd = employee.year_to_date
        remaining_ss = max(0.0, SS_WAGE_BASE - ytd.social_security_wages)
        employee_ss = round(min(gross, remaining_ss) * SS_RATE, 2)
        employer_ss = round(min(gross, remaining_ss) * SS_RATE, 2)
        employee_medicare = round(gross * MEDICARE_RATE, 2)
        employer_medicare = round(gross * MEDICARE_RATE, 2)
        over = ytd.medicare_wages + gross - ADDITIONAL_MEDICARE_THRESHOLD
        additional_base = min(gross, max(0.0, over))
        additional_medicare = round(additional_base * ADDITIONAL_MEDICARE_RATE, 2)

        w4 = employee.w4
        filing_status = w4.filing_status
        if w4.multiple_jobs and filing_status == "Married Filing Jointly":
            filing_status = "Single"
        regular = max(0.0, gross - supplemental)
        annual_wages = regular * periods + w4.other_income - w4.deductions
        std_ded = STANDARD_DEDUCTIONS.get(filing_status, 16100.0)
        taxable = max(0.0, annual_wages - std_ded)
        brackets = BRACKETS.get(filing_status, BRACKETS["Single"])
        annual_tax = self._bracket_tax(taxable, brackets)
        annual_tax = max(0.0, annual_tax - w4.dependents_amount)
        fit_regular = round(annual_tax / periods + w4.extra_withholding, 2)
        supp_over = max(0.0, ytd.supplemental_wages + supplemental - SUPPLEMENTAL_THRESHOLD)
        supp_at_22 = max(0.0, supplemental - supp_over)
        supplemental_fit = round(supp_at_22 * SUPPLEMENTAL_RATE + supp_over * SUPPLEMENTAL_OVER_RATE, 2)
        fit_total = round(fit_regular + supplemental_fit, 2)

        state = employee.home_address.state if employee.home_address else ""
        state_rate = STATE_INCOME_RATES.get(state, 0.0)
        state_income = round(gross * state_rate, 2)

        futa_remaining = max(0.0, FUTA_WAGE_BASE - ytd.futa_wages)
        futa_rate = FUTA_FULL_RATE if company.futa_credit_reduction else FUTA_EFFECTIVE_RATE
        futa = round(futa_rate * min(gross, futa_remaining), 2)
        suta_rate, suta_base = SUTA_RATES.get(company.filing_state, (0.0, 0.0))
        suta_remaining = max(0.0, suta_base - ytd.suta_wages)
        suta = round(suta_rate * min(gross, suta_remaining), 2)

        employee_taxes = [
            EmployeeTaxLine(tax_name="Federal Income Tax", amount=fit_total, employee=True, employer=False),
            EmployeeTaxLine(tax_name="Social Security", amount=employee_ss, employee=True, employer=False),
            EmployeeTaxLine(tax_name="Medicare", amount=employee_medicare, employee=True, employer=False),
        ]
        if additional_medicare > 0:
            employee_taxes.append(EmployeeTaxLine(tax_name="Additional Medicare", amount=additional_medicare, employee=True, employer=False))
        if state_income > 0:
            employee_taxes.append(EmployeeTaxLine(tax_name=f"{state} State Income Tax", amount=state_income, employee=True, employer=False))
        employer_taxes = [
            EmployeeTaxLine(tax_name="Social Security", amount=employer_ss, employee=False, employer=True),
            EmployeeTaxLine(tax_name="Medicare", amount=employer_medicare, employee=False, employer=True),
            EmployeeTaxLine(tax_name="FUTA", amount=futa, employee=False, employer=True),
        ]
        if suta > 0:
            employer_taxes.append(EmployeeTaxLine(tax_name=f"{company.filing_state} SUTA", amount=suta, employee=False, employer=True))

        employee_tax_total = round(sum(t.amount for t in employee_taxes), 2)
        employer_tax_total = round(sum(t.amount for t in employer_taxes), 2)
        deductions_total = round(sum(d.amount for d in line.employee_deductions), 2)
        disposable = max(0.0, gross - employee_tax_total)
        garnishment = round(min(employee.child_support_garnishment, disposable * GARNISHMENT_CAP_RATE), 2)
        net = round(gross - employee_tax_total - deductions_total - garnishment, 2)

        line.gross_pay = gross
        line.net_pay = net
        line.employee_taxes = employee_taxes + employer_taxes
        line.child_support_garnishment = garnishment
        return gross, employee_tax_total, employer_tax_total, net, garnishment

    def _ach_debit(self, payroll: Payroll) -> float:
        if not payroll.totals:
            return 0.0
        net_pay_debit = sum(
            line.net_pay
            for line in payroll.employee_compensations
            if line.payment_method == "Direct Deposit" and not line.excluded
        )
        tax_debit = payroll.totals.employee_taxes + payroll.totals.employer_taxes
        return round(
            net_pay_debit + tax_debit + payroll.totals.reimbursements + payroll.totals.child_support_garnishment,
            2,
        )

    def _compute_blockers(self, payroll: Payroll) -> List[str]:
        blockers: List[str] = []
        company = self.config.companies.get(payroll.company_uuid)
        for line in payroll.employee_compensations:
            if line.excluded:
                continue
            emp = self.config.employees.get(line.employee_uuid)
            if not emp:
                blockers.append(f"Employee {line.employee_uuid} was not found")
                continue
            name = f"{emp.first_name} {emp.last_name}".strip()
            if emp.onboarding_status != "onboarding_completed":
                blockers.append(f"{name} has onboarding status {emp.onboarding_status}")
            if not emp.ssn:
                blockers.append(f"{name} is missing a Social Security number")
            if not emp.home_address or not emp.home_address.city:
                blockers.append(f"{name} is missing a home address")
            if not emp.payment_method:
                blockers.append(f"{name} is missing a payment method")
            if line.payment_method == "Direct Deposit" and not emp.employee_bank_account:
                blockers.append(f"{name} is set to Direct Deposit but has no bank account")
        if payroll.off_cycle_reason is None and company:
            transitions = [
                p
                for p in self.config.payrolls.values()
                if p.company_uuid == payroll.company_uuid
                and p.off_cycle_reason == "Transition from old pay schedule"
                and not p.processed
                and not p.skipped
            ]
            if transitions:
                blockers.append("Unresolved transition payrolls must be processed or skipped before running regular payroll")
        if payroll.totals and company:
            ach = self._ach_debit(payroll)
            if company.cash_balance < ach:
                blockers.append(f"Insufficient funds: cash balance {company.cash_balance:.2f} is less than ACH debit {ach:.2f}")
        return blockers

    def _calculate_payroll(self, payroll: Payroll):
        company = self.config.companies.get(payroll.company_uuid)
        if not company:
            return
        gross_total = 0.0
        net_total = 0.0
        ee_total = 0.0
        er_total = 0.0
        reimb_total = 0.0
        garnish_total = 0.0
        tax_map: Dict[str, Dict] = {}
        for line in payroll.employee_compensations:
            if line.excluded:
                line.gross_pay = 0.0
                line.net_pay = 0.0
                line.employee_taxes = []
                line.child_support_garnishment = 0.0
                continue
            employee = self.config.employees.get(line.employee_uuid)
            if not employee:
                continue
            g, ee, er, net, garnish = self._calculate_employee_line(payroll, line, employee, company)
            gross_total += g
            ee_total += ee
            er_total += er
            net_total += net
            garnish_total += garnish
            reimb_total += line.reimbursements
            for t in line.employee_taxes:
                entry = tax_map.setdefault(t.tax_name, {"amount": 0.0, "employer": False, "employee": True})
                entry["amount"] += t.amount
                if t.employer:
                    entry["employer"] = True
                if t.employee:
                    entry["employee"] = True
        payroll.totals = PayrollTotals(
            gross_pay=round(gross_total, 2),
            net_pay=round(net_total, 2),
            employee_taxes=round(ee_total, 2),
            employer_taxes=round(er_total, 2),
            reimbursements=round(reimb_total, 2),
            child_support_garnishment=round(garnish_total, 2),
            taxes=[
                EmployeeTaxLine(
                    tax_name=name,
                    amount=round(info["amount"], 2),
                    employee=bool(info["employee"]),
                    employer=bool(info["employer"]),
                )
                for name, info in sorted(tax_map.items())
            ],
        )
        payroll.submission_blockers = self._compute_blockers(payroll)

    def _federal_tax_amounts(self, payroll: Payroll):
        fed = 0.0
        futa = 0.0
        w2 = 0.0
        if payroll.totals:
            for t in payroll.totals.taxes:
                if t.tax_name == "FUTA":
                    futa += t.amount
                elif t.tax_name in ("Federal Income Tax", "Social Security", "Medicare", "Additional Medicare"):
                    fed += t.amount
                    if t.employee:
                        w2 += t.amount
        return round(fed, 2), round(futa, 2), round(w2, 2)

    def _update_ytd(self, employee: Employee, line: EmployeeCompensation):
        ytd = employee.year_to_date
        ytd.gross_pay = round(ytd.gross_pay + line.gross_pay, 2)
        ytd.social_security_wages = round(ytd.social_security_wages + line.gross_pay, 2)
        ytd.medicare_wages = round(ytd.medicare_wages + line.gross_pay, 2)
        ytd.futa_wages = round(ytd.futa_wages + line.gross_pay, 2)
        ytd.suta_wages = round(ytd.suta_wages + line.gross_pay, 2)
        ytd.supplemental_wages = round(ytd.supplemental_wages + sum(fc.amount for fc in line.fixed_compensations), 2)
        for t in line.employee_taxes:
            if not t.employee:
                continue
            if t.tax_name == "Federal Income Tax":
                ytd.federal_income_tax_withheld = round(ytd.federal_income_tax_withheld + t.amount, 2)
            elif t.tax_name == "Social Security":
                ytd.social_security_tax_withheld = round(ytd.social_security_tax_withheld + t.amount, 2)
            elif t.tax_name in ("Medicare", "Additional Medicare"):
                ytd.medicare_tax_withheld = round(ytd.medicare_tax_withheld + t.amount, 2)

    def _reverse_ytd(self, employee: Employee, line: EmployeeCompensation):
        ytd = employee.year_to_date
        ytd.gross_pay = round(max(0, ytd.gross_pay - line.gross_pay), 2)
        ytd.social_security_wages = round(max(0, ytd.social_security_wages - line.gross_pay), 2)
        ytd.medicare_wages = round(max(0, ytd.medicare_wages - line.gross_pay), 2)
        ytd.futa_wages = round(max(0, ytd.futa_wages - line.gross_pay), 2)
        ytd.suta_wages = round(max(0, ytd.suta_wages - line.gross_pay), 2)
        ytd.supplemental_wages = round(max(0, ytd.supplemental_wages - sum(fc.amount for fc in line.fixed_compensations)), 2)
        for t in line.employee_taxes:
            if not t.employee:
                continue
            if t.tax_name == "Federal Income Tax":
                ytd.federal_income_tax_withheld = round(max(0, ytd.federal_income_tax_withheld - t.amount), 2)
            elif t.tax_name == "Social Security":
                ytd.social_security_tax_withheld = round(max(0, ytd.social_security_tax_withheld - t.amount), 2)
            elif t.tax_name in ("Medicare", "Additional Medicare"):
                ytd.medicare_tax_withheld = round(max(0, ytd.medicare_tax_withheld - t.amount), 2)

    def _accrue_pto(self, employee: Employee, line: EmployeeCompensation):
        balances = employee.pto_balances
        balances["Vacation Hours"] = round(balances.get("Vacation Hours", 0.0) + 2.0, 2)
        balances["Sick Hours"] = round(balances.get("Sick Hours", 0.0) + 1.0, 2)
        for pto in line.paid_time_off:
            if pto.hours and pto.name in balances:
                balances[pto.name] = round(max(0.0, balances[pto.name] - pto.hours), 2)

    def _make_stub(self, payroll: Payroll, line: EmployeeCompensation, employee: Employee) -> PayStub:
        comp = self._active_compensation(employee, self._parse_date(payroll.pay_period.end_date))
        rate = comp.rate if comp else 0.0
        sched = self.config.pay_schedules.get(payroll.pay_period.pay_schedule_uuid)
        freq = sched.frequency if sched else "Every other week"
        periods = self._periods_per_year(freq)
        earnings = []
        for hc in line.hourly_compensations:
            if comp and comp.payment_unit == "Salary" and hc.name == "Regular Hours":
                amount = comp.rate / periods
            else:
                amount = hc.hours * rate * hc.compensation_multiplier
            earnings.append(PayStubEarning(name=hc.name, hours=round(hc.hours, 2), amount=round(amount, 2)))
        for pto in line.paid_time_off:
            if pto.hours:
                earnings.append(PayStubEarning(name=pto.name, hours=round(pto.hours, 2), amount=round(pto.hours * rate, 2)))
        for fc in line.fixed_compensations:
            earnings.append(PayStubEarning(name=fc.name, hours=0.0, amount=round(fc.amount, 2)))
        taxes = [PayStubTax(name=t.tax_name, amount=round(t.amount, 2)) for t in line.employee_taxes if t.employee]
        deductions = [PayStubDeduction(name=d.name, amount=round(d.amount, 2)) for d in line.employee_deductions]
        total_taxes = round(sum(t.amount for t in taxes), 2)
        total_deductions = round(sum(d.amount for d in deductions), 2)
        return PayStub(
            uuid=self._new_uuid(f"stub-{payroll.payroll_uuid}-{employee.uuid}"),
            payroll_uuid=payroll.payroll_uuid,
            employee_uuid=employee.uuid,
            check_date=payroll.check_date,
            gross_pay=round(line.gross_pay, 2),
            net_pay=round(line.net_pay, 2),
            total_taxes=total_taxes,
            total_deductions=total_deductions,
            earnings=earnings,
            taxes=taxes,
            employee_deductions=deductions,
        )

    def _filing_due_date(self, form_type: str, period: str) -> str:
        if form_type == "941":
            m = re.match(r"Q([1-4]) (\d{4})", period)
            if m:
                q = int(m.group(1))
                year = int(m.group(2))
                due = {1: date(year, 4, 30), 2: date(year, 7, 31), 3: date(year, 10, 31), 4: date(year + 1, 1, 31)}
                return self._fmt_date(due[q])
        year = int(re.search(r"(\d{4})", period).group(1))
        return self._fmt_date(date(year + 1, 1, 31))

    def _ensure_filing(self, company_uuid: str, form_type: str, period: str) -> TaxFiling:
        for f in self.config.tax_filings.values():
            if f.company_uuid == company_uuid and f.form_type == form_type and f.period == period:
                return f
        filing = TaxFiling(
            uuid=self._new_uuid(f"filing-{form_type}-{period}"),
            company_uuid=company_uuid,
            form_type=form_type,
            period=period,
            due_date=self._filing_due_date(form_type, period),
        )
        self.config.tax_filings[filing.uuid] = filing
        return filing

    def _update_tax_filings(self, payroll: Payroll):
        company_uuid = payroll.company_uuid
        check = self._parse_date(payroll.check_date)
        fed, futa, w2 = self._federal_tax_amounts(payroll)
        q = (check.month - 1) // 3 + 1
        f941 = self._ensure_filing(company_uuid, "941", f"Q{q} {check.year}")
        f941.total_tax = round(f941.total_tax + fed, 2)
        f940 = self._ensure_filing(company_uuid, "940", str(check.year))
        f940.total_tax = round(f940.total_tax + futa, 2)
        fw2 = self._ensure_filing(company_uuid, "W-2", str(check.year))
        fw2.total_tax = round(fw2.total_tax + w2, 2)

    def _reverse_tax_filings(self, payroll: Payroll):
        company_uuid = payroll.company_uuid
        check = self._parse_date(payroll.check_date)
        fed, futa, w2 = self._federal_tax_amounts(payroll)
        q = (check.month - 1) // 3 + 1
        for f in self.config.tax_filings.values():
            if f.company_uuid == company_uuid and f.form_type == "941" and f.period == f"Q{q} {check.year}":
                f.total_tax = round(max(0, f.total_tax - fed), 2)
            if f.company_uuid == company_uuid and f.form_type == "940" and f.period == str(check.year):
                f.total_tax = round(max(0, f.total_tax - futa), 2)
            if f.company_uuid == company_uuid and f.form_type == "W-2" and f.period == str(check.year):
                f.total_tax = round(max(0, f.total_tax - w2), 2)

    def _submit_payroll(self, payroll: Payroll):
        if not payroll.calculated_at:
            return False, self._error("payroll_not_calculated")
        if payroll.processed:
            return False, self._error("invalid_operation", "The payroll is already processed.")
        blockers = self._compute_blockers(payroll)
        if blockers:
            return False, self._error("submission_blocked", "; ".join(blockers))
        if self._now() > self._parse_dt(payroll.payroll_deadline):
            return False, self._error("payroll_deadline_passed")
        company = self.config.companies.get(payroll.company_uuid)
        if not company:
            return False, self._error("not_found", "Company for payroll was not found.")
        ach = self._ach_debit(payroll)
        if company.cash_balance < ach:
            return False, self._error("insufficient_funds")
        company.cash_balance = round(company.cash_balance - ach, 2)
        if company.bank_account:
            company.bank_account.balance = round(company.bank_account.balance - ach, 2)
        payroll.processed = True
        payroll.processed_date = self.config.current_time
        fed, futa, w2 = self._federal_tax_amounts(payroll)
        company.federal_tax_liability_ytd = round(company.federal_tax_liability_ytd + fed, 2)
        for line in payroll.employee_compensations:
            if line.excluded:
                continue
            emp = self.config.employees.get(line.employee_uuid)
            if not emp:
                continue
            self._update_ytd(emp, line)
            self._accrue_pto(emp, line)
            stub = self._make_stub(payroll, line, emp)
            self.config.pay_stubs[stub.uuid] = stub
        self._update_tax_filings(payroll)
        payroll.payroll_status_meta = self._status_meta(payroll)
        return True, payroll.model_dump()

    def _deposit_due_date(self, payroll: Payroll) -> Optional[date]:
        company = self.config.companies.get(payroll.company_uuid)
        if not company:
            return None
        check = self._parse_date(payroll.check_date)
        if company.deposit_schedule == "monthly":
            ny, nm = (check.year + 1, 1) if check.month == 12 else (check.year, check.month + 1)
            return date(ny, nm, 15)
        # semiweekly: Wed after Wed-Fri payday; Fri after Sat-Tue payday
        wd = check.weekday()
        if wd in (2, 3, 4):  # Wed, Thu, Fri
            days_ahead = (2 - wd) % 7 or 7
        else:
            days_ahead = (4 - wd) % 7 or 7
        return check + timedelta(days=days_ahead)

    # ------------------------------------------------------------------
    # Tools — Company
    # ------------------------------------------------------------------

    @tool
    def company_get(self, company_uuid: str) -> dict:
        """Read one company by UUID.

        Args:
            company_uuid: UUID of the company to fetch.

        Returns:
            The Company object, or a not_found error envelope.
        """
        company = self.config.companies.get(company_uuid)
        if not company:
            return self._error("not_found")
        return company.model_dump()

    @tool
    def company_update(self, company_uuid: str, name: Optional[str] = None, address: Optional[dict] = None,
                       bank_account: Optional[dict] = None, filing_state: Optional[str] = None,
                       version: str = "") -> dict:
        """Update mutable company fields.

        Args:
            company_uuid: Company UUID.
            name: New DBA name.
            address: New company address dict.
            bank_account: New funding bank account dict.
            filing_state: New filing state.
            version: Current version token; required.

        Returns:
            The updated Company, or an error envelope.
        """
        company = self.config.companies.get(company_uuid)
        if not company:
            return self._error("not_found")
        if not version or company.version != version:
            return self._error("version_conflict")
        if address is not None:
            try:
                parsed = Address(**address)
            except Exception:
                return self._error("invalid_attribute_value")
            if not self._valid_state(parsed.state) or not self._valid_zip(parsed.zip):
                return self._error("invalid_attribute_value")
            company.address = parsed
        if filing_state is not None:
            if not self._valid_state(filing_state):
                return self._error("invalid_attribute_value")
            company.filing_state = filing_state
        if name is not None:
            company.name = name
        if bank_account is not None:
            company.bank_account = BankAccount(
                uuid=self._new_uuid(f"bank-{company_uuid}"),
                name=bank_account.get("name", ""),
                routing_number=bank_account.get("routing_number", ""),
                account_number=self._mask_account(bank_account.get("account_number", "")),
                account_type=bank_account.get("account_type", "Checking"),
                balance=float(bank_account.get("balance", 0.0)),
            )
        company.version = self._new_version(f"company-{company_uuid}")
        return company.model_dump()

    @tool
    def location_create(self, company_uuid: str, street_1: str, city: str, state: str, zip: str,
                        phone_number: Optional[str] = None, mailing_address: bool = False,
                        filing_address: bool = False) -> dict:
        """Create a Location for a company.

        Args:
            company_uuid: Owning company.
            street_1: Street line 1.
            city: City.
            state: 2-letter state.
            zip: ZIP code.
            phone_number: Optional phone.
            mailing_address: True if mailing address.
            filing_address: True if filing address.

        Returns:
            The created Location, or an error envelope.
        """
        company = self.config.companies.get(company_uuid)
        if not company:
            return self._error("not_found")
        if not self._valid_state(state) or not self._valid_zip(zip):
            return self._error("invalid_attribute_value")
        location = Location(
            uuid=self._new_uuid(f"location-{company_uuid}"),
            company_uuid=company_uuid,
            version=self._new_version(f"location-{company_uuid}"),
            street_1=street_1,
            city=city,
            state=state,
            zip=zip,
            phone_number=phone_number,
            mailing_address=bool(mailing_address),
            filing_address=bool(filing_address),
        )
        if filing_address:
            for loc in company.locations:
                loc.filing_address = False
        company.locations.append(location)
        self.config.locations[location.uuid] = location
        return location.model_dump()

    # ------------------------------------------------------------------
    # Tools — Employees & compensation
    # ------------------------------------------------------------------

    @tool
    def employee_create(self, company_uuid: str, first_name: str, last_name: str, email: Optional[str] = None,
                        ssn: str = "", home_address: Optional[dict] = None, work_email: Optional[str] = None,
                        payment_method: Optional[str] = None, onboarding_status: Optional[str] = None,
                        state: Optional[str] = None) -> dict:
        """Create an employee.

        Args:
            company_uuid: Owning company.
            first_name: Legal first name.
            last_name: Legal last name.
            email: Optional email.
            ssn: 9-digit SSN.
            home_address: Home address dict.
            work_email: Optional work email.
            payment_method: Direct Deposit or Check.
            onboarding_status: Employee onboarding status.
            state: Optional state override for the home address.

        Returns:
            The created Employee, or an error envelope.
        """
        company = self.config.companies.get(company_uuid)
        if not company:
            return self._error("not_found")
        if not self._valid_ssn(ssn):
            return self._error("invalid_ssn")
        if home_address is None:
            return self._error("invalid_attribute_value", "home_address is required.")
        try:
            address_data = dict(home_address)
            if state and not address_data.get("state"):
                address_data["state"] = state
            parsed_address = Address(**address_data)
        except Exception:
            return self._error("invalid_attribute_value")
        if not self._valid_state(parsed_address.state) or not self._valid_zip(parsed_address.zip):
            return self._error("invalid_attribute_value")
        pm = payment_method or "Check"
        if pm not in PAYMENT_METHODS:
            return self._error("invalid_attribute_value")
        ob = onboarding_status or "admin_onboarding_incomplete"
        if ob not in ONBOARDING_STATUSES:
            return self._error("invalid_attribute_value")
        employee = Employee(
            uuid=self._new_uuid(f"employee-{company_uuid}"),
            company_uuid=company_uuid,
            first_name=first_name,
            last_name=last_name,
            ssn=self._mask_ssn(ssn),
            email=email,
            home_address=parsed_address,
            work_email=work_email,
            payment_method=pm,
            onboarding_status=ob,
            version=self._new_version(f"employee-{company_uuid}"),
            created_at=self.config.current_time,
        )
        self.config.employees[employee.uuid] = employee
        return employee.model_dump()

    @tool
    def employee_get(self, employee_uuid: str) -> dict:
        """Read one employee by UUID.

        Args:
            employee_uuid: Employee UUID.

        Returns:
            The Employee object, or a not_found error envelope.
        """
        employee = self.config.employees.get(employee_uuid)
        if not employee:
            return self._error("not_found")
        return employee.model_dump()

    @tool
    def employee_update(self, employee_uuid: str, fields: dict, version: str = "") -> dict:
        """Update employee fields.

        Args:
            employee_uuid: Employee UUID.
            fields: Map of employee fields to change.
            version: Current employee version.

        Returns:
            The updated Employee, or an error envelope.
        """
        employee = self.config.employees.get(employee_uuid)
        if not employee:
            return self._error("not_found")
        if not version or employee.version != version:
            return self._error("version_conflict")
        fields = fields or {}
        if "payment_method" in fields:
            pm = fields["payment_method"]
            if pm not in PAYMENT_METHODS:
                return self._error("invalid_attribute_value")
            employee.payment_method = pm
        if "onboarding_status" in fields:
            ob = fields["onboarding_status"]
            if ob not in ONBOARDING_STATUSES:
                return self._error("invalid_attribute_value")
            employee.onboarding_status = ob
        if "home_address" in fields:
            try:
                employee.home_address = Address(**fields["home_address"])
            except Exception:
                return self._error("invalid_attribute_value")
        if "w4" in fields:
            try:
                w4_data = dict(fields["w4"])
                w4_data.setdefault("filing_status", employee.w4.filing_status)
                if w4_data["filing_status"] not in FILING_STATUSES:
                    return self._error("invalid_attribute_value")
                employee.w4 = W4Elections(**w4_data)
            except Exception:
                return self._error("invalid_attribute_value")
        if "state_w4" in fields:
            employee.state_w4 = fields["state_w4"]
        if "employee_bank_account" in fields:
            if fields["employee_bank_account"] is None:
                employee.employee_bank_account = None
            else:
                employee.employee_bank_account = EmployeeBankAccount(**fields["employee_bank_account"])
        if "deductions" in fields:
            employee.deductions = [EmployeeDeductionLine(**d) for d in fields["deductions"]]
        if "benefits" in fields:
            employee.benefits = [BenefitLine(**b) for b in fields["benefits"]]
        if "child_support_garnishment" in fields:
            employee.child_support_garnishment = float(fields["child_support_garnishment"])
        for key in ("first_name", "last_name", "email", "phone", "work_email"):
            if key in fields:
                setattr(employee, key, fields[key])
        employee.version = self._new_version(f"employee-{employee_uuid}")
        return employee.model_dump()

    @tool
    def employee_list(self, company_uuid: str, terminated: Optional[bool] = None, page: int = 1,
                      per: int = 25) -> dict:
        """List employees of a company.

        Args:
            company_uuid: Owning company.
            terminated: Optional filter to terminated or active employees.
            page: Page number.
            per: Page size.

        Returns:
            A paginated list of Employee objects.
        """
        if company_uuid not in self.config.companies:
            return self._error("not_found")
        employees = [e for e in self.config.employees.values() if e.company_uuid == company_uuid]
        if terminated is not None:
            employees = [e for e in employees if e.terminated == terminated]
        employees = sorted(employees, key=lambda e: (e.created_at, e.uuid))
        start = (max(1, page) - 1) * max(1, per)
        page_items = employees[start:start + max(1, per)]
        return {
            "data": [e.model_dump() for e in page_items],
            "total": len(employees),
            "page": max(1, page),
            "per": max(1, per),
        }

    @tool
    def employee_terminate(self, employee_uuid: str, termination_date: str, run_termination_payroll: bool = False) -> dict:
        """Terminate an employee.

        Args:
            employee_uuid: Employee UUID.
            termination_date: Date services ended.
            run_termination_payroll: Whether to create the termination payroll.

        Returns:
            The updated Employee, or an error envelope.
        """
        employee = self.config.employees.get(employee_uuid)
        if not employee:
            return self._error("not_found")
        if employee.terminated:
            return self._error("invalid_operation", "The employee is already terminated.")
        try:
            term_date = self._parse_date(termination_date)
        except Exception:
            return self._error("invalid_attribute_value")
        employee.terminated = True
        employee.termination_date = self._fmt_date(term_date)
        if run_termination_payroll:
            sched = self.config.pay_schedules.get(employee.pay_schedule_uuid or "")
            if sched:
                old_ends = [
                    self._parse_date(p.end_date)
                    for p in self.config.pay_periods.values()
                    if p.pay_schedule_uuid == sched.uuid
                ]
                last_end = max(old_ends) if old_ends else self._parse_date(sched.anchor_end_of_pay_period)
                period_start = last_end + timedelta(days=1)
            else:
                period_start = term_date - timedelta(days=13)
            period_end = term_date
            check = term_date
            deadline = self._deadline_for(check)
            if self._parse_dt(deadline) < self._now():
                deadline = self.config.current_time
            payroll = Payroll(
                payroll_uuid=self._new_uuid(f"termination-{employee_uuid}"),
                company_uuid=employee.company_uuid,
                payroll_deadline=deadline,
                check_date=self._fmt_date(check),
                pay_period=PayPeriodInfo(
                    start_date=self._fmt_date(period_start),
                    end_date=self._fmt_date(period_end),
                    pay_schedule_uuid=employee.pay_schedule_uuid or "",
                ),
                off_cycle_reason="Termination",
                version=self._new_version(f"termination-{employee_uuid}"),
                payroll_type="off_cycle",
                terminated_employee_uuid=employee.uuid,
            )
            payroll.payroll_status_meta = self._status_meta(payroll)
            self.config.payrolls[payroll.payroll_uuid] = payroll
        employee.version = self._new_version(f"employee-{employee_uuid}")
        return employee.model_dump()

    @tool
    def job_create(self, employee_uuid: str, title: str, hire_date: str,
                   two_percent_shareholder: bool = False) -> dict:
        """Create a Job for an employee.

        Args:
            employee_uuid: Employee UUID.
            title: Job title.
            hire_date: Hire date.
            two_percent_shareholder: Whether the employee is a 2% shareholder.

        Returns:
            The created Job, or an error envelope.
        """
        employee = self.config.employees.get(employee_uuid)
        if not employee:
            return self._error("not_found")
        try:
            self._parse_date(hire_date)
        except Exception:
            return self._error("invalid_attribute_value")
        job = Job(
            uuid=self._new_uuid(f"job-{employee_uuid}"),
            employee_uuid=employee_uuid,
            title=title,
            hire_date=hire_date,
            two_percent_shareholder=bool(two_percent_shareholder),
        )
        self.config.jobs[job.uuid] = job
        return job.model_dump()

    @tool
    def compensation_create(self, job_uuid: str, rate: float, payment_unit: str, flsa_status: str,
                            effective_date: str) -> dict:
        """Create a Compensation attached to a Job.

        Args:
            job_uuid: Parent job.
            rate: Pay rate.
            payment_unit: Hour, Salary, Commission, or Piecework.
            flsa_status: Exempt or Nonexempt.
            effective_date: Rate effective date.

        Returns:
            The created Compensation, or an error envelope.
        """
        job = self.config.jobs.get(job_uuid)
        if not job:
            return self._error("not_found")
        if rate <= 0:
            return self._error("invalid_attribute_value", "Rate must be greater than zero.")
        if payment_unit not in PAYMENT_UNITS:
            return self._error("invalid_attribute_value")
        if flsa_status not in FLSA_STATUSES:
            return self._error("invalid_attribute_value")
        try:
            self._parse_date(effective_date)
        except Exception:
            return self._error("invalid_attribute_value")
        compensation = Compensation(
            uuid=self._new_uuid(f"comp-{job_uuid}"),
            job_uuid=job_uuid,
            rate=float(rate),
            payment_unit=payment_unit,
            flsa_status=flsa_status,
            effective_date=effective_date,
        )
        self.config.compensations[compensation.uuid] = compensation
        return compensation.model_dump()

    # ------------------------------------------------------------------
    # Tools — Pay schedules & periods
    # ------------------------------------------------------------------

    @tool
    def pay_schedule_create(self, company_uuid: str, frequency: str, anchor_pay_date: str,
                            anchor_end_of_pay_period: str, day_1: Optional[int] = None,
                            day_2: Optional[int] = None, custom_name: Optional[str] = None,
                            auto_payroll: bool = True) -> dict:
        """Create a pay schedule and derive its pay periods and payrolls.

        Args:
            company_uuid: Owning company.
            frequency: Every week, Every other week, Twice per month, or Monthly.
            anchor_pay_date: First pay date.
            anchor_end_of_pay_period: End of the first period.
            day_1: First pay day for Twice per month.
            day_2: Second pay day for Twice per month.
            custom_name: Optional schedule name.
            auto_payroll: Auto-submit at deadline.

        Returns:
            The created PaySchedule, or an error envelope.
        """
        company = self.config.companies.get(company_uuid)
        if not company:
            return self._error("not_found")
        if frequency not in FREQUENCIES:
            return self._error("invalid_attribute_value")
        if frequency == "Twice per month" and (day_1 is None or day_2 is None):
            return self._error("invalid_attribute_value", "Twice per month requires day_1 and day_2.")
        try:
            self._parse_date(anchor_pay_date)
            self._parse_date(anchor_end_of_pay_period)
        except Exception:
            return self._error("invalid_attribute_value")
        if self._pending_termination_payroll(company_uuid):
            return self._error("invalid_operation", "A pending termination payroll blocks pay schedule changes.")
        schedule = PaySchedule(
            uuid=self._new_uuid(f"schedule-{company_uuid}"),
            company_uuid=company_uuid,
            version=self._new_version(f"schedule-{company_uuid}"),
            frequency=frequency,
            anchor_pay_date=anchor_pay_date,
            anchor_end_of_pay_period=anchor_end_of_pay_period,
            day_1=day_1,
            day_2=day_2,
            custom_name=custom_name,
            auto_payroll=bool(auto_payroll),
        )
        has_existing = any(s.company_uuid == company_uuid for s in self.config.pay_schedules.values())
        if not has_existing:
            employee_uuids = sorted(e.uuid for e in self.config.employees.values() if e.company_uuid == company_uuid)
            schedule.employee_uuids = employee_uuids
            for eid in employee_uuids:
                emp = self.config.employees.get(eid)
                if emp:
                    emp.pay_schedule_uuid = schedule.uuid
        start, end = self._period_bounds_from_anchor(frequency, anchor_end_of_pay_period, day_1, day_2)
        schedule.next_period_start = self._fmt_date(start)
        schedule.next_period_end = self._fmt_date(end)
        schedule.next_check_date = anchor_pay_date
        self.config.pay_schedules[schedule.uuid] = schedule
        self._generate_period_and_payroll(schedule)
        return schedule.model_dump()

    @tool
    def pay_schedule_update(self, pay_schedule_uuid: str, fields: dict, version: str = "") -> dict:
        """Update an existing pay schedule.

        Args:
            pay_schedule_uuid: Pay schedule UUID.
            fields: Schedule fields to update.
            version: Current schedule version.

        Returns:
            The updated PaySchedule, or an error envelope.
        """
        schedule = self.config.pay_schedules.get(pay_schedule_uuid)
        if not schedule:
            return self._error("not_found")
        if not version or schedule.version != version:
            return self._error("version_conflict")
        if self._pending_termination_payroll(schedule.company_uuid):
            return self._error("invalid_operation", "A pending termination payroll blocks pay schedule changes.")
        fields = fields or {}
        try:
            new_schedule = self._apply_schedule_change(schedule, fields)
        except ValueError as exc:
            if str(exc) == "missing_days":
                return self._error("invalid_attribute_value", "Twice per month requires day_1 and day_2.")
            return self._error("invalid_attribute_value")
        return new_schedule.model_dump()

    @tool
    def pay_schedule_assign(self, company_uuid: str, schedule_type: str, employee_uuids: Optional[list] = None,
                            partial_assignment: Optional[dict] = None) -> dict:
        """Assign employees to a pay schedule.

        Args:
            company_uuid: Owning company.
            schedule_type: by_employee or by_department.
            employee_uuids: Employees to assign when by_employee.
            partial_assignment: Optional partial assignment payload.

        Returns:
            The assignment result, or an error envelope.
        """
        if company_uuid not in self.config.companies:
            return self._error("not_found")
        if self._pending_termination_payroll(company_uuid):
            return self._error("invalid_operation", "A pending termination payroll blocks pay schedule assignment.")
        schedules = sorted(
            [s for s in self.config.pay_schedules.values() if s.company_uuid == company_uuid],
            key=lambda s: s.uuid,
        )
        if not schedules:
            return self._error("invalid_operation", "No pay schedules exist for this company.")
        target_uuid = None
        if partial_assignment and partial_assignment.get("schedule_uuid"):
            target_uuid = partial_assignment.get("schedule_uuid")
        schedule = next((s for s in schedules if s.uuid == target_uuid), schedules[0])
        if schedule_type == "by_employee":
            if not employee_uuids:
                return self._error("invalid_attribute_value", "employee_uuids are required for by_employee assignment.")
            assigned = sorted(e for e in employee_uuids if e in self.config.employees)
            for eid in assigned:
                emp = self.config.employees[eid]
                emp.pay_schedule_uuid = schedule.uuid
                if eid not in schedule.employee_uuids:
                    schedule.employee_uuids.append(eid)
            schedule.employee_uuids = sorted(schedule.employee_uuids)
        else:
            emps = [e for e in self.config.employees.values() if e.company_uuid == company_uuid]
            if employee_uuids:
                emps = [e for e in emps if e.uuid in employee_uuids]
            schedule.employee_uuids = sorted(e.uuid for e in emps)
            for e in emps:
                e.pay_schedule_uuid = schedule.uuid
        return {
            "schedule_uuid": schedule.uuid,
            "schedule_type": schedule_type,
            "assigned_employees": schedule.employee_uuids,
        }

    @tool
    def pay_schedule_list(self, company_uuid: str) -> dict:
        """List pay schedules for a company.

        Args:
            company_uuid: Owning company.

        Returns:
            A list of PaySchedule objects, or an error envelope.
        """
        if company_uuid not in self.config.companies:
            return self._error("not_found")
        schedules = sorted(
            [s for s in self.config.pay_schedules.values() if s.company_uuid == company_uuid],
            key=lambda s: s.uuid,
        )
        return [s.model_dump() for s in schedules]

    @tool
    def pay_period_list(self, company_uuid: str, start_date: Optional[str] = None,
                        end_date: Optional[str] = None, payroll_types: Optional[list] = None) -> dict:
        """List pay periods for a company.

        Args:
            company_uuid: Owning company.
            start_date: Optional filter start date.
            end_date: Optional filter end date.
            payroll_types: Optional filter to regular or transition periods.

        Returns:
            A list of PayPeriod objects, or an error envelope.
        """
        if company_uuid not in self.config.companies:
            return self._error("not_found")
        periods = [p for p in self.config.pay_periods.values() if p.company_uuid == company_uuid]
        if start_date:
            periods = [p for p in periods if p.start_date >= start_date]
        if end_date:
            periods = [p for p in periods if p.end_date <= end_date]
        if payroll_types:
            periods = [p for p in periods if p.payroll_type in payroll_types]
        periods = sorted(periods, key=lambda p: (p.start_date, p.uuid))
        return [p.model_dump() for p in periods]

    # ------------------------------------------------------------------
    # Tools — Payroll lifecycle
    # ------------------------------------------------------------------

    @tool
    def payroll_list(self, company_uuid: str, processing_statuses: Optional[list] = None,
                     payroll_types: Optional[list] = None, start_date: Optional[str] = None,
                     end_date: Optional[str] = None, page: int = 1, per: int = 25) -> dict:
        """List payrolls for a company.

        Args:
            company_uuid: Owning company.
            processing_statuses: processed or unprocessed; absent means processed only.
            payroll_types: regular or off_cycle filter.
            start_date: Optional filter start date.
            end_date: Optional filter end date.
            page: Page number.
            per: Page size, max 100.

        Returns:
            A paginated list of Payroll objects, or an error envelope.
        """
        if company_uuid not in self.config.companies:
            return self._error("not_found")
        payrolls = [p for p in self.config.payrolls.values() if p.company_uuid == company_uuid]
        if processing_statuses:
            statuses = set(processing_statuses)
            if "unprocessed" in statuses and "processed" not in statuses:
                payrolls = [p for p in payrolls if not p.processed]
            elif "processed" in statuses and "unprocessed" not in statuses:
                payrolls = [p for p in payrolls if p.processed]
        else:
            payrolls = [p for p in payrolls if p.processed]
        if payroll_types:
            payrolls = [p for p in payrolls if p.payroll_type in payroll_types]
        if start_date:
            payrolls = [p for p in payrolls if p.check_date >= start_date]
        if end_date:
            payrolls = [p for p in payrolls if p.check_date <= end_date]
        payrolls = sorted(payrolls, key=lambda p: (p.check_date, p.payroll_uuid))
        per = min(max(1, per), 100)
        start = (max(1, page) - 1) * per
        page_items = payrolls[start:start + per]
        return [p.model_dump() for p in page_items]

    @tool
    def payroll_get(self, payroll_uuid: str, include: str = "taxes,benefits,deductions") -> dict:
        """Read one payroll.

        Args:
            payroll_uuid: Payroll UUID.
            include: Comma-separated includes (accepted for compatibility).

        Returns:
            The Payroll object, or a not_found error envelope.
        """
        payroll = self.config.payrolls.get(payroll_uuid)
        if not payroll:
            return self._error("not_found")
        return payroll.model_dump()

    @tool
    def payroll_prepare(self, payroll_uuid: str) -> dict:
        """Prepare an unprocessed payroll for editing.

        Args:
            payroll_uuid: Payroll UUID.

        Returns:
            The prepared Payroll with editable employee_compensations, or an error envelope.
        """
        payroll = self.config.payrolls.get(payroll_uuid)
        if not payroll:
            return self._error("not_found")
        if payroll.processed:
            return self._error("invalid_operation", "The payroll is already processed.")
        self._populate_employee_compensations(payroll)
        payroll.version = self._new_version(f"payroll-{payroll_uuid}")
        payroll.payroll_status_meta = self._status_meta(payroll)
        result = payroll.model_dump()
        result["fixed_compensation_types"] = FIXED_COMPENSATION_TYPES
        return result

    @tool
    def payroll_update(self, payroll_uuid: str, employee_compensations: list, version: str = "") -> dict:
        """Update employee compensation lines on a prepared payroll.

        Args:
            payroll_uuid: Payroll UUID.
            employee_compensations: List of employee compensation update objects.
            version: Current payroll version.

        Returns:
            The updated Payroll, or an error envelope.
        """
        payroll = self.config.payrolls.get(payroll_uuid)
        if not payroll:
            return self._error("not_found")
        if payroll.processed:
            return self._error("invalid_operation", "The payroll is already processed.")
        if not version or payroll.version != version:
            return self._error("version_conflict")
        self._populate_employee_compensations(payroll)
        by_uuid = {line.employee_uuid: line for line in payroll.employee_compensations}
        for upd in employee_compensations or []:
            eid = upd.get("employee_uuid")
            line = by_uuid.get(eid)
            if not line:
                continue
            employee = self.config.employees.get(eid)
            flsa = "Nonexempt"
            if employee:
                comp = self._active_compensation(employee, self._parse_date(payroll.pay_period.end_date))
                flsa = comp.flsa_status if comp else "Nonexempt"
            if "excluded" in upd:
                line.excluded = bool(upd["excluded"])
            if "payment_method" in upd:
                if upd["payment_method"] in PAYMENT_METHODS:
                    line.payment_method = upd["payment_method"]
            if "fixed_compensations" in upd:
                line.fixed_compensations = [FixedCompensation(**fc) for fc in upd["fixed_compensations"]]
            if "paid_time_off" in upd:
                line.paid_time_off = [PaidTimeOffLine(**pto) for pto in upd["paid_time_off"]]
            if "hourly_compensations" in upd:
                new_lines = []
                for hc in upd["hourly_compensations"]:
                    name = hc.get("name", "Regular Hours")
                    if flsa == "Exempt" and name != "Regular Hours":
                        continue
                    new_lines.append(HourlyCompensation(**hc))
                line.hourly_compensations = new_lines
            if "reimbursements" in upd:
                line.reimbursements = float(upd.get("reimbursements", 0.0))
            if "employee_deductions" in upd:
                line.employee_deductions = [EmployeeDeductionLine(**d) for d in upd["employee_deductions"]]
            if "benefits" in upd:
                line.benefits = [BenefitLine(**b) for b in upd["benefits"]]
        payroll.version = self._new_version(f"payroll-{payroll_uuid}")
        return payroll.model_dump()

    @tool
    def payroll_calculate(self, payroll_uuid: str) -> dict:
        """Calculate a prepared payroll.

        Args:
            payroll_uuid: Payroll UUID.

        Returns:
            The calculated Payroll with totals and submission_blockers, or an error envelope.
        """
        payroll = self.config.payrolls.get(payroll_uuid)
        if not payroll:
            return self._error("not_found")
        if payroll.processed:
            return self._error("invalid_operation", "The payroll is already processed.")
        self._populate_employee_compensations(payroll)
        self._calculate_payroll(payroll)
        payroll.calculated_at = self.config.current_time
        payroll.payroll_status_meta = self._status_meta(payroll)
        return payroll.model_dump()

    @tool
    def payroll_submit(self, payroll_uuid: str) -> dict:
        """Submit a calculated payroll.

        Args:
            payroll_uuid: Payroll UUID.

        Returns:
            The processed Payroll, or an error envelope.
        """
        payroll = self.config.payrolls.get(payroll_uuid)
        if not payroll:
            return self._error("not_found")
        ok, result = self._submit_payroll(payroll)
        return result

    @tool
    def payroll_cancel(self, payroll_uuid: str) -> dict:
        """Cancel a submitted payroll while it is cancellable.

        Args:
            payroll_uuid: Payroll UUID.

        Returns:
            The reverted Payroll, or an error envelope.
        """
        payroll = self.config.payrolls.get(payroll_uuid)
        if not payroll:
            return self._error("not_found")
        if not payroll.processed:
            return self._error("not_cancellable")
        meta = self._status_meta(payroll)
        if not meta.cancellable:
            return self._error("not_cancellable")
        company = self.config.companies.get(payroll.company_uuid)
        if company:
            ach = self._ach_debit(payroll)
            company.cash_balance = round(company.cash_balance + ach, 2)
            if company.bank_account:
                company.bank_account.balance = round(company.bank_account.balance + ach, 2)
            fed, _futa, _w2 = self._federal_tax_amounts(payroll)
            company.federal_tax_liability_ytd = round(max(0, company.federal_tax_liability_ytd - fed), 2)
        for line in payroll.employee_compensations:
            emp = self.config.employees.get(line.employee_uuid)
            if emp:
                self._reverse_ytd(emp, line)
        self._reverse_tax_filings(payroll)
        # Remove generated pay stubs for this payroll.
        to_remove = [k for k, v in self.config.pay_stubs.items() if v.payroll_uuid == payroll.payroll_uuid]
        for k in to_remove:
            self.config.pay_stubs.pop(k, None)
        payroll.processed = False
        payroll.processed_date = None
        payroll.calculated_at = None
        payroll.payroll_status_meta.payroll_late = False
        payroll.version = self._new_version(f"payroll-{payroll_uuid}")
        return payroll.model_dump()

    @tool
    def payroll_skip(self, payroll_uuid: str, skip_reason: Optional[str] = None) -> dict:
        """Mark a transition or off-cycle payroll as skipped.

        Args:
            payroll_uuid: Payroll UUID.
            skip_reason: Optional reason for skipping.

        Returns:
            The updated Payroll, or an error envelope.
        """
        payroll = self.config.payrolls.get(payroll_uuid)
        if not payroll:
            return self._error("not_found")
        if payroll.processed:
            return self._error("invalid_operation", "A processed payroll cannot be skipped.")
        payroll.skipped = True
        payroll.skip_reason = skip_reason or "Skipped"
        return payroll.model_dump()

    @tool
    def payroll_receipt(self, payroll_uuid: str) -> dict:
        """Return the PayrollReceipt artifact for a processed payroll.

        Args:
            payroll_uuid: Processed payroll UUID.

        Returns:
            The PayrollReceipt, or a not_found error envelope.
        """
        payroll = self.config.payrolls.get(payroll_uuid)
        if not payroll or not payroll.processed:
            return self._error("not_found")
        company = self.config.companies.get(payroll.company_uuid)
        net_pay_debit = round(
            sum(
                line.net_pay
                for line in payroll.employee_compensations
                if line.payment_method == "Direct Deposit" and not line.excluded
            ),
            2,
        )
        tax_debit = round(
            (payroll.totals.employee_taxes if payroll.totals else 0)
            + (payroll.totals.employer_taxes if payroll.totals else 0),
            2,
        )
        reimbursement_debit = round(payroll.totals.reimbursements if payroll.totals else 0, 2)
        garnish_debit = round(payroll.totals.child_support_garnishment if payroll.totals else 0, 2)
        total_ach = round(net_pay_debit + tax_debit + reimbursement_debit + garnish_debit, 2)
        taxes: List[TaxAgencyLine] = []
        if payroll.totals:
            for t in sorted(payroll.totals.taxes, key=lambda x: x.tax_name):
                state = ""
                m = re.search(r"^([A-Z]{2}) (State Income Tax|SUTA)$", t.tax_name)
                if m:
                    state = m.group(1)
                if t.tax_name in ("Federal Income Tax", "Social Security", "Medicare", "Additional Medicare"):
                    agency = "Internal Revenue Service"
                elif state:
                    agency = STATE_AGENCIES.get(state, "State Tax Agency")
                else:
                    agency = "Internal Revenue Service"
                taxes.append(TaxAgencyLine(agency=agency, name=t.tax_name, amount=round(t.amount, 2)))
        employee_lines = []
        for line in payroll.employee_compensations:
            if line.excluded:
                continue
            emp_tax = round(sum(t.amount for t in line.employee_taxes if t.employee), 2)
            employee_lines.append(
                ReceiptEmployeeLine(
                    employee_uuid=line.employee_uuid,
                    net_pay=round(line.net_pay, 2),
                    reimbursements=round(line.reimbursements, 2),
                    child_support_garnishment=round(line.child_support_garnishment, 2),
                    taxes=emp_tax,
                )
            )
        receipt = PayrollReceipt(
            receipt_uuid=payroll.payroll_uuid,
            name_of_sender=payroll.company_uuid,
            debit_date=payroll.check_date,
            totals=ReceiptTotals(
                total_ach_debit=total_ach,
                tax_debit=tax_debit,
                net_pay_debit=net_pay_debit,
                reimbursement_debit=reimbursement_debit,
                child_support_garnishment_debit=garnish_debit,
            ),
            taxes=taxes,
            employee_compensations=employee_lines,
        )
        if company:
            receipt.name_of_sender = company.name or company.legal_name
        return receipt.model_dump()

    @tool
    def pay_stub_get(self, payroll_uuid: str, employee_uuid: str) -> dict:
        """Return a processed payroll's pay stub for one employee.

        Args:
            payroll_uuid: Payroll UUID.
            employee_uuid: Employee UUID.

        Returns:
            The PayStub, or a not_found error envelope.
        """
        payroll = self.config.payrolls.get(payroll_uuid)
        if not payroll or not payroll.processed:
            return self._error("not_found")
        for stub in self.config.pay_stubs.values():
            if stub.payroll_uuid == payroll_uuid and stub.employee_uuid == employee_uuid:
                return stub.model_dump()
        return self._error("not_found")

    @tool
    def pay_stubs_list(self, employee_uuid: str) -> dict:
        """List all pay stubs for one employee.

        Args:
            employee_uuid: Employee UUID.

        Returns:
            An array of PayStub objects, or an error envelope.
        """
        if employee_uuid not in self.config.employees:
            return self._error("not_found")
        stubs = sorted(
            [s for s in self.config.pay_stubs.values() if s.employee_uuid == employee_uuid],
            key=lambda s: (s.check_date, s.uuid),
        )
        return [s.model_dump() for s in stubs]

    # ------------------------------------------------------------------
    # Tools — Contractors
    # ------------------------------------------------------------------

    @tool
    def contractor_create(self, company_uuid: str, type: str = "Individual", wage_type: str = "Hourly",
                          hourly_rate: Optional[float] = None, fixed_amount: Optional[float] = None,
                          business_name: Optional[str] = None, address: Optional[dict] = None,
                          email: Optional[str] = None) -> dict:
        """Create a 1099-NEC contractor.

        Args:
            company_uuid: Owning company.
            type: Individual or Business.
            wage_type: Hourly or Fixed.
            hourly_rate: Hourly rate for Hourly contractors.
            fixed_amount: Fixed amount for Fixed contractors.
            business_name: Business contractor name.
            address: Contractor address dict.
            email: Optional email.

        Returns:
            The created Contractor, or an error envelope.
        """
        if company_uuid not in self.config.companies:
            return self._error("not_found")
        if type not in ("Individual", "Business"):
            return self._error("invalid_attribute_value")
        if wage_type not in ("Hourly", "Fixed"):
            return self._error("invalid_attribute_value")
        if wage_type == "Hourly" and (hourly_rate is None or hourly_rate <= 0):
            return self._error("invalid_attribute_value", "Hourly contractors require a positive hourly_rate.")
        if wage_type == "Fixed" and (fixed_amount is None or fixed_amount <= 0):
            return self._error("invalid_attribute_value", "Fixed contractors require a positive fixed_amount.")
        try:
            parsed_address = Address(**(address or {}))
        except Exception:
            return self._error("invalid_attribute_value")
        contractor = Contractor(
            uuid=self._new_uuid(f"contractor-{company_uuid}"),
            company_uuid=company_uuid,
            type=type,
            wage_type=wage_type,
            hourly_rate=float(hourly_rate) if hourly_rate is not None else None,
            fixed_amount=float(fixed_amount) if fixed_amount is not None else None,
            business_name=business_name,
            address=parsed_address,
            email=email,
        )
        self.config.contractors[contractor.uuid] = contractor
        return contractor.model_dump()

    @tool
    def contractor_list(self, company_uuid: str) -> dict:
        """List contractors for a company.

        Args:
            company_uuid: Owning company.

        Returns:
            A list of Contractor objects, or an error envelope.
        """
        if company_uuid not in self.config.companies:
            return self._error("not_found")
        contractors = sorted(
            [c for c in self.config.contractors.values() if c.company_uuid == company_uuid],
            key=lambda c: c.uuid,
        )
        return [c.model_dump() for c in contractors]

    def _build_contractor_payments(self, contractor_payments: List[dict], persist: bool) -> List[ContractorPayment]:
        payments: List[ContractorPayment] = []
        for item in contractor_payments:
            contractor = self.config.contractors.get(item.get("contractor_uuid"))
            if not contractor:
                raise KeyError(item.get("contractor_uuid"))
            check = item.get("date", "")
            debit = check
            if check:
                check_date = self._parse_date(check)
                debit = self._fmt_date(check_date - timedelta(days=6))
            bonus = float(item.get("bonus", 0.0) or 0.0)
            reimbursement = float(item.get("reimbursement", 0.0) or 0.0)
            wage = float(item.get("wage", 0.0) or 0.0)
            hours = float(item.get("hours", 0.0) or 0.0)
            if contractor.wage_type == "Hourly":
                rate = contractor.hourly_rate or 0.0
                if hours <= 0:
                    raise ValueError("hourly")
                wage_total = round(hours * rate + bonus, 2)
            else:
                rate = None
                if wage <= 0:
                    raise ValueError("fixed")
                wage_total = round(wage + bonus, 2)
            may_cancel = True
            if debit and self._parse_date(debit) <= self._now().date():
                may_cancel = False
            payments.append(
                ContractorPayment(
                    uuid=self._new_uuid(f"contractor-payment"),
                    contractor_uuid=contractor.uuid,
                    wage_type=contractor.wage_type,
                    wage=wage,
                    bonus=bonus,
                    reimbursement=reimbursement,
                    hours=hours,
                    hourly_rate=rate,
                    wage_total=wage_total,
                    payment_method=item.get("payment_method", "Check"),
                    status="Unfunded",
                    check_date=check,
                    debit_date=debit,
                    may_cancel=may_cancel,
                )
            )
        return payments

    @tool
    def contractor_payment_group_preview(self, company_uuid: str, contractor_payments: list) -> dict:
        """Preview a contractor payment group without moving money.

        Args:
            company_uuid: Owning company.
            contractor_payments: Payment inputs.

        Returns:
            The previewed group, or an error envelope.
        """
        if company_uuid not in self.config.companies:
            return self._error("not_found")
        try:
            payments = self._build_contractor_payments(contractor_payments or [], persist=False)
        except KeyError as exc:
            return self._error("not_found", f"Contractor {exc} was not found.")
        except ValueError as exc:
            return self._error("invalid_operation", "Bad wage_type data for contractor payment.")
        check_date = payments[0].check_date if payments else self._fmt_date(self._now().date())
        debit_date = payments[0].debit_date if payments else check_date
        return ContractorPaymentGroup(
            uuid=self._new_uuid(f"contractor-preview-{company_uuid}"),
            company_uuid=company_uuid,
            check_date=check_date,
            debit_date=debit_date,
            status="Unfunded",
            creation_token=self._new_uuid(f"creation-{company_uuid}"),
            contractor_payments=payments,
        ).model_dump()

    @tool
    def contractor_payment_group_create(self, company_uuid: str, check_date: str, contractor_payments: list,
                                        payment_method: str = "Check", creation_token: Optional[str] = None) -> dict:
        """Create an Unfunded contractor payment group.

        Args:
            company_uuid: Owning company.
            check_date: Payment date.
            contractor_payments: Payment inputs.
            payment_method: Direct Deposit or Check.
            creation_token: Idempotency token.

        Returns:
            The created group, or an error envelope.
        """
        if company_uuid not in self.config.companies:
            return self._error("not_found")
        if creation_token:
            for group in self.config.contractor_payment_groups.values():
                if group.creation_token == creation_token and group.company_uuid == company_uuid:
                    return group.model_dump()
        try:
            payments = self._build_contractor_payments(contractor_payments or [], persist=True)
        except KeyError as exc:
            return self._error("not_found", f"Contractor {exc} was not found.")
        except ValueError:
            return self._error("invalid_operation", "Bad wage_type data for contractor payment.")
        try:
            self._parse_date(check_date)
        except Exception:
            return self._error("invalid_attribute_value")
        for p in payments:
            p.payment_method = payment_method
            p.check_date = check_date
            if p.debit_date and self._parse_date(p.debit_date) <= self._now().date():
                p.may_cancel = False
        debit_date = self._fmt_date(self._parse_date(check_date) - timedelta(days=6))
        group = ContractorPaymentGroup(
            uuid=self._new_uuid(f"contractor-group-{company_uuid}"),
            company_uuid=company_uuid,
            check_date=check_date,
            debit_date=debit_date,
            status="Unfunded",
            creation_token=creation_token,
            contractor_payments=payments,
        )
        self.config.contractor_payment_groups[group.uuid] = group
        return group.model_dump()

    @tool
    def contractor_payment_group_submit(self, group_uuid: str) -> dict:
        """Submit a contractor payment group.

        Args:
            group_uuid: Contractor payment group UUID.

        Returns:
            The funded group, or an error envelope.
        """
        group = self.config.contractor_payment_groups.get(group_uuid)
        if not group:
            return self._error("not_found")
        if group.status == "Funded":
            return self._error("invalid_operation", "The group is already funded.")
        company = self.config.companies.get(group.company_uuid)
        total = round(sum(p.wage_total + p.reimbursement for p in group.contractor_payments), 2)
        if company and company.cash_balance < total:
            return self._error("insufficient_funds")
        if company:
            company.cash_balance = round(company.cash_balance - total, 2)
        group.status = "Funded"
        for p in group.contractor_payments:
            p.status = "Funded"
            p.may_cancel = False
        return group.model_dump()

    @tool
    def contractor_payment_group_cancel(self, group_uuid: str) -> dict:
        """Cancel a contractor payment group.

        Args:
            group_uuid: Contractor payment group UUID.

        Returns:
            The canceled group, or an error envelope.
        """
        group = self.config.contractor_payment_groups.get(group_uuid)
        if not group:
            return self._error("not_found")
        if group.canceled:
            return self._error("invalid_operation", "The group is already canceled.")
        if group.status == "Funded" or not all(p.may_cancel for p in group.contractor_payments):
            return self._error("group_not_cancellable")
        group.canceled = True
        group.status = "Cancelled"
        for p in group.contractor_payments:
            p.status = "Cancelled"
        return group.model_dump()

    @tool
    def contractor_payment_list(self, company_uuid: str, start_date: Optional[str] = None,
                                end_date: Optional[str] = None) -> dict:
        """List contractor payments for a company with totals.

        Args:
            company_uuid: Owning company.
            start_date: Optional filter start date.
            end_date: Optional filter end date.

        Returns:
            A dict with payments and totals, or an error envelope.
        """
        if company_uuid not in self.config.companies:
            return self._error("not_found")
        payments = []
        for group in self.config.contractor_payment_groups.values():
            if group.company_uuid != company_uuid or group.canceled:
                continue
            for p in group.contractor_payments:
                if start_date and p.check_date < start_date:
                    continue
                if end_date and p.check_date > end_date:
                    continue
                payments.append(p)
        payments = sorted(payments, key=lambda p: (p.check_date, p.uuid))
        total = round(sum(p.wage_total + p.reimbursement for p in payments), 2)
        return {
            "data": [p.model_dump() for p in payments],
            "totals": {"wage_total": round(sum(p.wage_total for p in payments), 2), "total": total},
        }

    # ------------------------------------------------------------------
    # Tools — Compliance & clock
    # ------------------------------------------------------------------

    @tool
    def tax_filing_list(self, company_uuid: str, form_type: Optional[str] = None,
                        status: Optional[str] = None) -> dict:
        """List tax filings for a company.

        Args:
            company_uuid: Owning company.
            form_type: Optional form type filter.
            status: Optional status filter.

        Returns:
            A list of TaxFiling objects, or an error envelope.
        """
        if company_uuid not in self.config.companies:
            return self._error("not_found")
        filings = [f for f in self.config.tax_filings.values() if f.company_uuid == company_uuid]
        if form_type:
            filings = [f for f in filings if f.form_type == form_type]
        if status:
            filings = [f for f in filings if f.status == status]
        filings = sorted(filings, key=lambda f: (f.form_type, f.period, f.uuid))
        return [f.model_dump() for f in filings]

    def _payrolls_in_filing_period(self, filing: TaxFiling) -> List[Payroll]:
        result = []
        if filing.form_type == "941":
            m = re.match(r"Q([1-4]) (\d{4})", filing.period)
            if not m:
                return result
            q = int(m.group(1))
            year = int(m.group(2))
            start = date(year, (q - 1) * 3 + 1, 1)
            end = self._last_day(year, q * 3)
            for p in self.config.payrolls.values():
                if p.company_uuid == filing.company_uuid:
                    check = self._parse_date(p.check_date)
                    if start <= check <= end:
                        result.append(p)
        else:
            year = int(re.search(r"(\d{4})", filing.period).group(1))
            for p in self.config.payrolls.values():
                if p.company_uuid == filing.company_uuid and self._parse_date(p.check_date).year == year:
                    result.append(p)
        return result

    @tool
    def tax_filing_submit(self, tax_filing_uuid: str) -> dict:
        """Submit a tax filing.

        Args:
            tax_filing_uuid: Tax filing UUID.

        Returns:
            The accepted TaxFiling, or an error envelope.
        """
        filing = self.config.tax_filings.get(tax_filing_uuid)
        if not filing:
            return self._error("not_found")
        if filing.status == "accepted":
            return self._error("already_filed")
        payrolls = self._payrolls_in_filing_period(filing)
        if not payrolls:
            filing.status = "not_required"
            return filing.model_dump()
        if any(not p.processed for p in payrolls):
            return self._error("incomplete_data", "Not all constituent payrolls are processed.")
        if filing.total_tax <= 0:
            return self._error("incomplete_data", "Filing data is incomplete.")
        today = self._now().date()
        due = self._parse_date(filing.due_date)
        if today > due:
            months = max(1, (today.year - due.year) * 12 + (today.month - due.month))
            ftf = min(0.25, 0.05 * months) * filing.total_tax
            ftp = min(0.25, 0.005 * months) * filing.total_tax
            penalty = round(ftf + ftp, 2)
            filing.penalty = round(filing.penalty + penalty, 2)
            company = self.config.companies.get(filing.company_uuid)
            if company:
                company.cash_balance = round(company.cash_balance - penalty, 2)
        filing.status = "accepted"
        filing.filed_at = self.config.current_time
        return filing.model_dump()

    # ------------------------------------------------------------------
    # advance_time internals
    # ------------------------------------------------------------------

    def _auto_submit_due_payrolls(self, digest: dict):
        now = self._now()
        today = now.date()
        for p in sorted(self.config.payrolls.values(), key=lambda x: x.payroll_uuid):
            if p.processed or p.skipped:
                continue
            sched = self.config.pay_schedules.get(p.pay_period.pay_schedule_uuid)
            if not sched or not sched.auto_payroll:
                continue
            deadline_date = self._parse_date(p.payroll_deadline[:10])
            if deadline_date > today:
                continue
            if not p.calculated_at:
                self._populate_employee_compensations(p)
                self._calculate_payroll(p)
                p.calculated_at = self.config.current_time
            ok, result = self._submit_payroll(p)
            if ok:
                digest["payrolls_submitted"].append(
                    {
                        "payroll_uuid": p.payroll_uuid,
                        "check_date": p.check_date,
                        "gross_pay": p.totals.gross_pay if p.totals else 0.0,
                        "net_pay": p.totals.net_pay if p.totals else 0.0,
                    }
                )
            else:
                p.payroll_status_meta.payroll_late = True
                p.check_date = self._fmt_date(self._parse_date(p.check_date) + timedelta(days=1))
                digest["deadlines_missed"].append(
                    {"payroll_uuid": p.payroll_uuid, "check_date": p.check_date, "deadline": p.payroll_deadline}
                )

    def _mark_late_payrolls(self, digest: dict):
        now = self._now()
        for p in sorted(self.config.payrolls.values(), key=lambda x: x.payroll_uuid):
            if p.processed or p.skipped:
                continue
            if not p.payroll_status_meta.payroll_late and now > self._parse_dt(p.payroll_deadline):
                p.payroll_status_meta.payroll_late = True
                p.check_date = self._fmt_date(self._parse_date(p.check_date) + timedelta(days=1))
                digest["deadlines_missed"].append(
                    {"payroll_uuid": p.payroll_uuid, "check_date": p.check_date, "deadline": p.payroll_deadline}
                )

    def _apply_deposit_penalties(self, digest: dict):
        today = self._now().date()
        for p in sorted(self.config.payrolls.values(), key=lambda x: x.payroll_uuid):
            if p.processed or p.skipped or p.deposit_penalty_applied:
                continue
            due = self._deposit_due_date(p)
            if not due or today <= due:
                continue
            tax = (p.totals.employee_taxes + p.totals.employer_taxes) if p.totals else 0.0
            days_late = (today - due).days
            rate = 0.02 if days_late <= 5 else (0.05 if days_late <= 15 else 0.10)
            penalty = round(tax * rate, 2)
            p.deposit_penalty_applied = True
            if penalty > 0:
                company = self.config.companies.get(p.company_uuid)
                if company:
                    company.cash_balance = round(company.cash_balance - penalty, 2)
                digest["penalties"].append(
                    {
                        "entity": f"Payroll {p.payroll_uuid}",
                        "amount": penalty,
                        "reason": f"Late federal tax deposit ({days_late} days)",
                    }
                )

    def _accrue_filing_penalties(self, digest: dict):
        today = self._now().date()
        for f in sorted(self.config.tax_filings.values(), key=lambda x: x.uuid):
            if f.status == "accepted":
                continue
            due = self._parse_date(f.due_date)
            if today <= due:
                continue
            months = max(1, (today.year - due.year) * 12 + (today.month - due.month))
            ftf = min(0.25, 0.05 * months) * f.total_tax
            ftp = min(0.25, 0.005 * months) * f.total_tax
            penalty = round(ftf + ftp, 2)
            if penalty > f.penalty:
                added = round(penalty - f.penalty, 2)
                f.penalty = round(penalty, 2)
                company = self.config.companies.get(f.company_uuid)
                if company:
                    company.cash_balance = round(company.cash_balance - added, 2)
                digest["penalties"].append(
                    {"entity": f"TaxFiling {f.form_type} {f.period}", "amount": added, "reason": "Late filing"}
                )

    def _update_deposit_schedule(self):
        for company in self.config.companies.values():
            total = 0.0
            for f in self.config.tax_filings.values():
                if f.company_uuid == company.uuid and f.form_type == "941":
                    total += f.total_tax
            company.deposit_schedule = "semiweekly" if total > 50000 else "monthly"

    def _reset_ytd(self):
        for emp in self.config.employees.values():
            emp.year_to_date = YearToDate()
        for company in self.config.companies.values():
            company.federal_tax_liability_ytd = 0.0

    def _collect_due(self, digest: dict):
        today = self._now().date()
        filings_due = []
        for f in sorted(self.config.tax_filings.values(), key=lambda x: x.uuid):
            if f.status == "accepted":
                continue
            due = self._parse_date(f.due_date)
            if today <= due <= today + timedelta(days=30):
                filings_due.append(
                    {
                        "uuid": f.uuid,
                        "form_type": f.form_type,
                        "period": f.period,
                        "due_date": f.due_date,
                        "total_tax": round(f.total_tax, 2),
                    }
                )
        digest["filings_due"] = filings_due
        deposits_due = []
        for company in self.config.companies.values():
            month_total = 0.0
            for p in self.config.payrolls.values():
                if p.company_uuid != company.uuid or not p.processed:
                    continue
                check = self._parse_date(p.check_date)
                if (check.year, check.month) == (today.year, today.month):
                    month_total += self._federal_tax_amounts(p)[0]
            if month_total > 0:
                ny, nm = (today.year + 1, 1) if today.month == 12 else (today.year, today.month + 1)
                deposits_due.append(
                    {
                        "company_uuid": company.uuid,
                        "period": f"{today.year}-{today.month:02d}",
                        "amount": round(month_total, 2),
                        "due_date": self._fmt_date(date(ny, nm, 15)),
                        "schedule": company.deposit_schedule,
                    }
                )
        digest["deposits_due"] = deposits_due

    @tool
    def advance_time(self, days: int, process_events: bool = True) -> dict:
        """Advance the simulation clock day by day.

        Args:
            days: Number of days to advance.
            process_events: Whether to process scheduled events while advancing.

        Returns:
            A digest of events: payrolls submitted, deadlines missed, deposits due,
            filings due, and penalties.
        """
        if days < 0:
            return self._error("invalid_attribute_value", "days must be non-negative.")
        digest = {
            "payrolls_submitted": [],
            "deadlines_missed": [],
            "deposits_due": [],
            "filings_due": [],
            "penalties": [],
        }
        for _ in range(days):
            current = self._now()
            if process_events:
                self._generate_upcoming_payrolls()
                self._auto_submit_due_payrolls(digest)
                self._mark_late_payrolls(digest)
                self._apply_deposit_penalties(digest)
                self._accrue_filing_penalties(digest)
                self._update_deposit_schedule()
            next_dt = current + timedelta(days=1)
            self.config.current_time = self._fmt_dt(next_dt)
            if next_dt.year != current.year and process_events:
                self._reset_ytd()
        self._collect_due(digest)
        digest["current_time"] = self.config.current_time
        return digest


TOOL_CLASS = PayrollDesk
