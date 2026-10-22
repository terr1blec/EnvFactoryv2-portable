from __future__ import annotations

from datetime import date, datetime, timedelta
from typing import Dict, List, Optional

from pydantic import BaseModel, Field, field_validator

from src.utils.decorator import tool


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _parse_d(s: str) -> date:
    return datetime.strptime(s, "%Y-%m-%d").date()


def _fmt_d(d: date) -> str:
    return d.strftime("%Y-%m-%d")


def _parse_ts(s: str) -> datetime:
    return datetime.strptime(s, "%Y-%m-%dT%H:%M:%SZ")


def _fmt_ts(d: datetime) -> str:
    return d.strftime("%Y-%m-%dT%H:%M:%SZ")


def _business_days_between(start: date, end: date, holidays: List[str]) -> int:
    """Number of business days from start (exclusive) to end (inclusive),
    counting only weekdays not in holidays."""
    out = 0
    d = start
    hol = set(holidays)
    while d < end:
        d += timedelta(days=1)
        if d.weekday() < 5 and _fmt_d(d) not in hol:
            out += 1
    return out


def _add_business_days(start: date, n: int, holidays: List[str]) -> date:
    """Advance n business days forward from start (exclusive), skipping weekends/holidays."""
    hol = set(holidays)
    d = start
    added = 0
    while added < n:
        d += timedelta(days=1)
        if d.weekday() < 5 and _fmt_d(d) not in hol:
            added += 1
    return d


def _15th_business_day_following_month(payroll_date: date, holidays: List[str]) -> date:
    """15th business day of the month following the month of payroll_date."""
    # first day of following month
    if payroll_date.month == 12:
        first_follow = date(payroll_date.year + 1, 1, 1)
    else:
        first_follow = date(payroll_date.year, payroll_date.month + 1, 1)
    # count business days from day before first_follow
    hol = set(holidays)
    d = first_follow - timedelta(days=1)
    added = 0
    while added < 15:
        d += timedelta(days=1)
        if d.weekday() < 5 and _fmt_d(d) not in hol:
            added += 1
    return d


def _add_months(d: date, months: int) -> date:
    """Return the date `months` months after d, clamping the day to month end."""
    total = d.year * 12 + (d.month - 1) + months
    year = total // 12
    month = total % 12 + 1
    if month in (4, 6, 9, 11):
        last = 30
    elif month == 2:
        last = 29 if (year % 4 == 0 and year % 100 != 0) or year % 400 == 0 else 28
    else:
        last = 31
    return date(year, month, min(d.day, last))


def _age_on(dob: date, as_of: date) -> int:
    years = as_of.year - dob.year
    if (as_of.month, as_of.day) < (dob.month, dob.day):
        years -= 1
    return years


class SourceBalance(BaseModel):
    balance_usd: float = Field(default=0.0, ge=0, description="Source balance in USD")
    vested_usd: float = Field(default=0.0, ge=0, description="Vested portion of the source balance in USD")


# ---------------------------------------------------------------------------
# Database Schema
# ---------------------------------------------------------------------------

class DeskProfile(BaseModel):
    desk_id: str = Field(default="desk_01JRK9Q2WM4Z", description="Recordkeeper identity locator")
    recordkeeper_name: str = Field(default="Crestline Retirement Services", description="Display name of the recordkeeper")
    default_currency: str = Field(default="USD", description="Always USD")
    plans: List[str] = Field(default_factory=lambda: ["plan_01JQA7W3L9Z2"], description="Plan ids this desk administers")
    business_day_holidays: List[str] = Field(default_factory=lambda: [
        "2025-01-01", "2025-01-20", "2025-02-17", "2025-05-26", "2025-06-19",
        "2025-07-04", "2025-09-01", "2025-10-13", "2025-11-11", "2025-11-27",
        "2025-12-25",
    ], description="Federal holiday dates used to count business days")
    limit_year: int = Field(default=2025, ge=2024, description="IRS plan-year limit table row in force")
    rmd_age: int = Field(default=73, description="SECURE 2.0 RMD age")
    policy_windows: Dict[str, int] = Field(default_factory=lambda: {
        "rollover_window_days": 60, "loan_due_days": 30, "loan_foreclosure_days": 90,
    }, description="Plan-document timers")


class Plan(BaseModel):
    plan_id: str = Field(default="plan_01JQA7W3L9Z2", description="Locator")
    employer_name: str = Field(default="Acme Corp", description="Sponsor employer name")
    ein: str = Field(default="123456789", description="Employer identification number")
    plan_year_start: str = Field(default="2025-01-01", description="First day of the plan year")
    plan_year_end: str = Field(default="2025-12-31", description="Last day of the plan year")
    plan_status: str = Field(default="ACTIVE", description="ACTIVE or TERMINATED")
    eligibility: Dict[str, object] = Field(default_factory=lambda: {
        "service_months": 12, "age_years": 21, "entry_semiannual": True,
    }, description="Eligibility conditions")
    auto_enroll_flag: bool = Field(default=False, description="Whether auto-enrollment applies")
    auto_enroll_pct: float = Field(default=0.0, ge=0, description="Default deferral percentage when auto-enrolled")
    def_election_limits: Dict[str, object] = Field(default_factory=lambda: {
        "max_elective_pct": 50.0, "catch_up_age": 50, "match_cap_pct": 6.0,
    }, description="Caps on participant deferral elections")
    match_formula: Dict[str, object] = Field(default_factory=lambda: {
        "type": "SAFE_HARBOR_BASIC", "match_pct": 100.0, "cap_pct": 3.0, "per_pay_period": True,
    }, description="How employer match is computed")
    vesting_schedule: Dict[str, object] = Field(default_factory=lambda: {
        "type": "GRADED_2_6", "table": {"1": 0, "2": 20, "3": 40, "4": 60, "5": 80, "6": 100},
    }, description="Vesting schedule")
    loan_features: Dict[str, object] = Field(default_factory=lambda: {
        "max_outstanding_usd": 50000, "vest_pct_cap": 50, "max_loans": 2,
        "min_amount_usd": 1000, "default_repayment_term_months": 60,
    }, description="Loan features")
    hardship_eligible: bool = Field(default=True, description="Whether hardship distributions are permitted")
    rmd_eligible_flag: bool = Field(default=True, description="Whether RMD rules apply")
    contribution_remittance_rule: str = Field(default="GENERAL_15BD", description="GENERAL_15BD or SMALL_PLAN_7BD")
    prior_year_hce_adp: Optional[float] = Field(default=None, description="Prior-year HCE ADP")
    prior_year_hce_acp: Optional[float] = Field(default=None, description="Prior-year HCE ACP")
    last_form_5500_filed_year: int = Field(default=2023, description="Last plan year whose Form 5500 was filed")
    created_at: str = Field(default="2020-01-01T00:00:00Z", description="Creation timestamp")
    updated_at: str = Field(default="2025-01-01T00:00:00Z", description="Last-update timestamp")


class DeferralElection(BaseModel):
    pre_tax_pct: float = Field(default=0.0, ge=0, description="Pre-tax deferral percent")
    roth_pct: float = Field(default=0.0, ge=0, description="Roth deferral percent")
    catch_up_flag: bool = Field(default=False, description="Whether catch-up election applies")
    effective_date: str = Field(default="2025-01-01", description="ISO date the election takes effect")


class Participant(BaseModel):
    participant_id: str = Field(..., description="Locator")
    plan_id: str = Field(..., description="Plan the participant belongs to")
    ssn_tail: str = Field(..., pattern=r"^\d{4}$", description="Last four digits of SSN")
    first_name: str = Field(..., description="First name")
    last_name: str = Field(..., description="Last name")
    date_of_birth: str = Field(..., description="ISO date of birth")
    hire_date: str = Field(..., description="ISO hire date")
    rehire_date: Optional[str] = Field(default=None, description="Rehire date if REHIRED")
    eligibility_date: Optional[str] = Field(default=None, description="First entry date after satisfying service and age")
    status: str = Field(default="ACTIVE", description="ACTIVE, TERMINATED, or REHIRED")
    termination_date: Optional[str] = Field(default=None, description="Distributable-event date for a termination distribution")
    years_of_vesting_service: float = Field(default=0.0, ge=0, description="Completed years of vesting service")
    hce: bool = Field(default=False, description="Highly compensated employee flag")
    age: int = Field(default=0, ge=0, description="Derived age")
    rmd_age_reached: bool = Field(default=False, description="Derived: attained rmd_age by prior calendar-year end")
    deferral_election: DeferralElection = Field(default_factory=DeferralElection, description="Effective-dated deferral election")
    last_pay_date: Optional[str] = Field(default=None, description="Most recent payroll date")
    created_at: str = Field(..., description="Creation timestamp")
    updated_at: str = Field(..., description="Last-update timestamp")


class Account(BaseModel):
    account_id: str = Field(..., description="Locator")
    participant_id: str = Field(..., description="Owner")
    plan_id: str = Field(..., description="Plan")
    sources: Dict[str, SourceBalance] = Field(default_factory=dict, description="Per-source balances")
    vested_balance_usd: float = Field(default=0.0, ge=0, description="Sum of vested_usd across sources")
    total_balance_usd: float = Field(default=0.0, ge=0, description="Sum of balance_usd across sources")
    loan_outstanding_usd: float = Field(default=0.0, ge=0, description="Principal balance of open loans")
    hardship_distributable: bool = Field(default=False, description="Whether deferral sources exist and plan is hardship_eligible")


class ContributionBatch(BaseModel):
    batch_id: str = Field(..., description="Locator")
    plan_id: str = Field(..., description="Plan")
    payroll_date: str = Field(..., description="Date the contribution was otherwise payable")
    pay_period_end: str = Field(..., description="End of the pay period")
    total_elective_usd: float = Field(default=0.0, ge=0, description="Sum of elective/roth/catch-up amounts")
    total_match_usd: float = Field(default=0.0, ge=0, description="Sum of employer-match amounts")
    total_employer_usd: float = Field(default=0.0, ge=0, description="Sum of other employer amounts")
    funds_remitted_on: Optional[str] = Field(default=None, description="Date set by record_trust_remittance")
    remittance_deadline: str = Field(..., description="Derived DOL remittance deadline")
    status: str = Field(default="PENDING_REMITTANCE", description="PENDING_REMITTANCE, REMITTED, or REJECTED")
    contributions_count: int = Field(default=0, ge=0, description="Number of contribution lines including rejected")


class Contribution(BaseModel):
    contribution_id: str = Field(..., description="Locator")
    batch_id: str = Field(..., description="Parent batch")
    plan_id: str = Field(..., description="Plan")
    participant_id: str = Field(..., description="Credited participant")
    account_id: str = Field(..., description="Credited account")
    source: str = Field(..., description="Source code")
    type: str = Field(..., description="Contribution type")
    gross_amount_usd: float = Field(default=0.0, ge=0, description="Contribution amount")
    annual_additions_current: float = Field(default=0.0, ge=0, description="Running year-to-date §415(c) additions")
    annual_deferral_current: float = Field(default=0.0, ge=0, description="Running year-to-date §402(g) elective-deferral total")
    status: str = Field(..., description="PENDING_REMITTANCE, REMITTED, or REJECTED")
    rejected_reason: Optional[str] = Field(default=None, description="Rejection reason")


class Remittance(BaseModel):
    remittance_id: str = Field(..., description="Locator")
    batch_id: str = Field(..., description="Settled batch")
    plan_id: str = Field(..., description="Plan")
    payroll_date: str = Field(..., description="Otherwise-payable date of the batch")
    funds_transferred_on: str = Field(..., description="Actual trust-transfer date")
    amount_usd: float = Field(default=0.0, ge=0, description="Dollars transferred")
    deadline: str = Field(..., description="Batch's derived remittance deadline")
    business_days_late: int = Field(default=0, ge=0, description="0 = on time; positive when late")
    status: str = Field(default="ON_TIME", description="ON_TIME or LATE")


class Loan(BaseModel):
    loan_id: str = Field(..., description="Locator")
    participant_id: str = Field(..., description="Borrower")
    account_id: str = Field(..., description="Pledged account")
    plan_id: str = Field(..., description="Plan")
    principal_usd: float = Field(default=0.0, ge=0, description="Origination amount")
    origination_date: str = Field(..., description="ISO origination date")
    vested_balance_at_issue_usd: float = Field(default=0.0, ge=0, description="Vested balance at origination")
    vested_pct_at_issue: float = Field(default=0.0, ge=0, description="Vested percentage at origination")
    interest_rate_pct: float = Field(default=0.0, ge=0, description="Annual interest rate")
    term_months: int = Field(default=60, ge=1, description="Repayment term in months")
    payment_frequency: str = Field(default="MONTHLY", description="MONTHLY or BIWEEKLY")
    status: str = Field(default="ACTIVE", description="ACTIVE, DUE, DEFAULT, FORECLOSED, or REPAID")
    unpaid_principal_usd: float = Field(default=0.0, ge=0, description="Remaining principal")
    last_repayment_date: Optional[str] = Field(default=None, description="Most recent repayment date")
    default_date: Optional[str] = Field(default=None, description="Date of deemed distribution")
    foreclosure_date: Optional[str] = Field(default=None, description="Date the loan was foreclosed")
    next_payment_due: Optional[str] = Field(default=None, description="Next scheduled payment due date")
    created_at: str = Field(..., description="Creation timestamp")
    updated_at: str = Field(..., description="Last-update timestamp")


class Distribution(BaseModel):
    distribution_id: str = Field(..., description="Locator")
    participant_id: str = Field(..., description="Payee")
    account_id: str = Field(..., description="Drawn account")
    plan_id: str = Field(..., description="Plan")
    type: str = Field(..., description="Distribution type code")
    source: str = Field(..., description="Source code drawn")
    gross_amount_usd: float = Field(default=0.0, ge=0, description="Gross amount")
    federal_withholding_pct: float = Field(default=0.0, ge=0, description="Federal withholding percent")
    state_withholding_pct: float = Field(default=0.0, ge=0, description="State withholding percent")
    net_amount_usd: float = Field(default=0.0, ge=0, description="Net amount after withholding")
    rollover_election: str = Field(default="NONE", description="NONE, DIRECT, or INDIRECT_60_DAY")
    rollover_window_end: Optional[str] = Field(default=None, description="For INDIRECT, paid_date + 60 calendar days")
    rollover_complete: bool = Field(default=False, description="Whether an indirect rollover was completed")
    taxable_amount_usd: float = Field(default=0.0, ge=0, description="Taxable portion after rollover")
    distributable_event_date: str = Field(..., description="Termination date, RMD required-begin date, or QDRO date")
    status: str = Field(..., description="PREPARED, PENDING_ROLLOVER, PROCESSED, TAXABLE_NOT_ROLLED, or VOIDED")
    paid_date: Optional[str] = Field(default=None, description="Date set by process_distribution")
    created_at: str = Field(..., description="Creation timestamp")
    updated_at: str = Field(..., description="Last-update timestamp")


class Forfeiture(BaseModel):
    forfeiture_id: str = Field(..., description="Locator")
    participant_id: str = Field(..., description="Participant forfeiting")
    account_id: str = Field(..., description="Account being reduced")
    source: str = Field(..., description="Employer source code")
    amount_usd: float = Field(default=0.0, ge=0, description="Non-vested amount forfeited")
    reason: str = Field(..., description="Reason")
    date: str = Field(..., description="ISO date of forfeiture")


class TestResult(BaseModel):
    test_id: str = Field(..., description="Locator")
    plan_id: str = Field(..., description="Plan")
    plan_year: int = Field(..., description="Plan year tested")
    hce_adp: float = Field(default=0.0, description="HCE deferral percentage")
    nhce_adp: float = Field(default=0.0, description="NHCE deferral percentage")
    hce_acp: float = Field(default=0.0, description="HCE match percentage")
    nhce_acp: float = Field(default=0.0, description="NHCE match percentage")
    adp_limit: float = Field(default=0.0, description="ADP limit")
    acp_limit: float = Field(default=0.0, description="ACP limit")
    adp_result: str = Field(default="PASS", description="PASS or FAIL")
    acp_result: str = Field(default="PASS", description="PASS or FAIL")
    adp_excess_usd: float = Field(default=0.0, ge=0, description="Excess contributions to correct (ADP)")
    acp_excess_usd: float = Field(default=0.0, ge=0, description="Excess contributions to correct (ACP)")
    status: str = Field(default="DRAFT", description="DRAFT or CERTIFIED")


class Statement(BaseModel):
    statement_id: str = Field(..., description="Locator")
    plan_id: str = Field(..., description="Plan")
    participant_id: str = Field(..., description="Recipient")
    account_id: str = Field(..., description="Account snapshot")
    as_of_date: str = Field(..., description="Period-end snapshot date")
    type: str = Field(default="QUARTERLY", description="QUARTERLY or ANNUAL")
    sources: Dict[str, SourceBalance] = Field(default_factory=dict, description="Source balances at as_of_date")
    total_balance_usd: float = Field(default=0.0, ge=0, description="Total account balance")
    vested_balance_usd: float = Field(default=0.0, ge=0, description="Vested balance")
    contributions_ytd_usd: float = Field(default=0.0, ge=0, description="Year-to-date contributions")
    earnings_ytd_usd: float = Field(default=0.0, ge=0, description="Year-to-date earnings")
    issued_date: str = Field(..., description="Date the statement is furnished")
    required_by: str = Field(..., description="as_of_date + 45 days")


class ReferenceTable(BaseModel):
    table: str = Field(..., description="Reference table name")
    data: List[dict] = Field(default_factory=list, description="Reference rows")


class QdroDocument(BaseModel):
    qdro_id: str = Field(..., description="Locator")
    participant_id: str = Field(..., description="Participant subject to QDRO")
    plan_id: str = Field(..., description="Plan")
    document_date: str = Field(..., description="Date of the QDRO document")
    status: str = Field(default="APPROVED", description="APPROVED or PENDING")


class MainModel(BaseModel):
    """Top-level scenario model holding every record collection and the clock."""
    current_time: str = Field(default="2025-07-15T09:00:00Z", description="Simulated wall clock, ISO-8601")
    profile: DeskProfile = Field(default_factory=DeskProfile, description="Desk profile singleton")
    plans: Dict[str, Plan] = Field(default_factory=dict, description="Plans keyed by plan_id")
    participants: Dict[str, Participant] = Field(default_factory=dict, description="Participants keyed by participant_id")
    accounts: Dict[str, Account] = Field(default_factory=dict, description="Accounts keyed by account_id")
    batches: Dict[str, ContributionBatch] = Field(default_factory=dict, description="Contribution batches keyed by batch_id")
    contributions: Dict[str, Contribution] = Field(default_factory=dict, description="Contributions keyed by contribution_id")
    remittances: Dict[str, Remittance] = Field(default_factory=dict, description="Remittances keyed by remittance_id")
    loans: Dict[str, Loan] = Field(default_factory=dict, description="Loans keyed by loan_id")
    distributions: Dict[str, Distribution] = Field(default_factory=dict, description="Distributions keyed by distribution_id")
    forfeitures: Dict[str, Forfeiture] = Field(default_factory=dict, description="Forfeitures keyed by forfeiture_id")
    tests: Dict[str, TestResult] = Field(default_factory=dict, description="ADP/ACP test results keyed by test_id")
    statements: Dict[str, Statement] = Field(default_factory=dict, description="Statements keyed by statement_id")
    qdros: Dict[str, QdroDocument] = Field(default_factory=dict, description="QDRO documents keyed by qdro_id")
    reference_tables: Dict[str, ReferenceTable] = Field(default_factory=dict, description="Shipped reference tables")

    # ID counters
    ticket_seq: int = Field(default=1000, ge=0, description="Counter for opaque IDs")
    request_seq: int = Field(default=1, ge=1, description="Counter for request ids")

    @field_validator("plans")
    @classmethod
    def _default_plan(cls, v):
        if not v:
            p = Plan()
            v = {p.plan_id: p}
        return v


# ---------------------------------------------------------------------------
# Reference data
# ---------------------------------------------------------------------------

def _reference_tables() -> Dict[str, ReferenceTable]:
    return {
        "vesting_schedules": ReferenceTable(table="vesting_schedules", data=[
            {"code": "GRADED_2_6", "table": {"1": 0, "2": 20, "3": 40, "4": 60, "5": 80, "6": 100}},
            {"code": "CLIFF_3", "table": {"1": 0, "2": 0, "3": 100}},
            {"code": "CLIFF_5", "table": {"1": 0, "2": 0, "3": 0, "4": 0, "5": 100}},
            {"code": "IMMEDIATE", "table": {"1": 100}},
        ]),
        "contribution_source_codes": ReferenceTable(table="contribution_source_codes", data=[
            {"code": c} for c in [
                "PRE_TAX_401K", "ROTH_401K", "CATCH_UP", "EMPLOYER_MATCH", "EMPLOYER_NON_ELECTIVE",
                "QNEC", "QMAC", "ROLLOVER", "AFTER_TAX",
            ]
        ]),
        "distribution_type_codes": ReferenceTable(table="distribution_type_codes", data=[
            {"code": c} for c in [
                "TERMINATION", "ROLLOVER_DIRECT", "ROLLOVER_INDIRECT", "HARDSHIP", "IN_SERVICE_AGE_59_5",
                "RMD", "QDRO", "DEATH", "DISABILITY",
            ]
        ]),
        "loan_status_codes": ReferenceTable(table="loan_status_codes", data=[
            {"code": c} for c in ["ACTIVE", "DUE", "DEFAULT", "FORECLOSED", "REPAID"]
        ]),
        "rollover_election_codes": ReferenceTable(table="rollover_election_codes", data=[
            {"code": c} for c in ["NONE", "DIRECT", "INDIRECT_60_DAY"]
        ]),
        "withholding_codes": ReferenceTable(table="withholding_codes", data=[
            {"code": "MANDATORY_20"}, {"code": "PREMATURE_10"}, {"code": "STATE_DEFAULT"}, {"code": "NONE"},
        ]),
        "remittance_rules": ReferenceTable(table="remittance_rules", data=[
            {"code": "GENERAL_15BD", "description": "15th business day of following month"},
            {"code": "SMALL_PLAN_7BD", "description": "7 business days after otherwise-payable date"},
        ]),
        "limit_year": ReferenceTable(table="limit_year", data=[
            {"limit_year": 2025, "elective_deferral": 23500, "catch_up": 7500,
             "annual_additions_415c": 70000, "comp_cap_401a17": 350000, "hce_threshold": 160000},
            {"limit_year": 2024, "elective_deferral": 23000, "catch_up": 7500,
             "annual_additions_415c": 69000, "comp_cap_401a17": 345000, "hce_threshold": 150000},
        ]),
        "match_formula_codes": ReferenceTable(table="match_formula_codes", data=[
            {"code": "SAFE_HARBOR_BASIC", "description": "100% up to 3% + 50% of 3-5%"},
            {"code": "SAFE_HARBOR_ENHANCED"}, {"code": "DOLLAR_PERCENT"}, {"code": "MATCH_NONE"},
        ]),
        "uniform_lifetime_rmd_factors": ReferenceTable(table="uniform_lifetime_rmd_factors", data=[
            {"age": 72, "factor": 27.4}, {"age": 73, "factor": 26.5}, {"age": 74, "factor": 25.5},
            {"age": 75, "factor": 24.6}, {"age": 76, "factor": 23.7}, {"age": 77, "factor": 22.9},
            {"age": 78, "factor": 22.0}, {"age": 79, "factor": 21.1}, {"age": 80, "factor": 20.2},
        ]),
        "participant_status_codes": ReferenceTable(table="participant_status_codes", data=[
            {"code": c} for c in ["ACTIVE", "TERMINATED", "REHIRED"]
        ]),
        "deadline_kind_codes": ReferenceTable(table="deadline_kind_codes", data=[
            {"code": c} for c in [
                "CONTRIBUTION_REMITTANCE", "FORM_5500", "RMD", "ROLLOVER_60_DAY", "LOAN_REPAYMENT",
                "LOAN_DEFAULT", "STATEMENT", "ADP_TEST", "CONTRIBUTION_LIMIT",
            ]
        ]),
    }


AUTHORING_POLICY = {
    "seed": [
        "/profile", "/plans", "/participants", "/accounts", "/batches", "/contributions",
        "/remittances", "/loans", "/distributions", "/forfeitures", "/tests", "/statements",
        "/reference_tables", "/qdros", "/ticket_seq",
    ],
    "advance": [
        "/batches", "/contributions", "/remittances", "/loans", "/distributions",
        "/forfeitures", "/tests", "/statements", "/participants", "/accounts", "/qdros",
        "/ticket_seq", "/current_time",
    ],
    "protected": [
        "/participants/*/participant_id", "/participants/*/plan_id", "/participants/*/date_of_birth",
        "/participants/*/hire_date", "/participants/*/ssn_tail",
        "/accounts/*/account_id", "/accounts/*/participant_id", "/accounts/*/plan_id",
        "/batches/*/batch_id", "/batches/*/plan_id", "/batches/*/remittance_deadline",
        "/contributions/*/contribution_id", "/remittances/*/remittance_id",
        "/loans/*/loan_id", "/distributions/*/distribution_id",
        "/plans/*",
    ],
    "collections": {
        "/participants": {"key": "participant_id", "counter": "/ticket_seq"},
        "/accounts": {"key": "account_id", "counter": "/ticket_seq"},
        "/batches": {"key": "batch_id", "counter": "/ticket_seq"},
        "/contributions": {"key": "contribution_id", "counter": "/ticket_seq"},
        "/remittances": {"key": "remittance_id", "counter": "/ticket_seq"},
        "/loans": {"key": "loan_id", "counter": "/ticket_seq"},
        "/distributions": {"key": "distribution_id", "counter": "/ticket_seq"},
        "/forfeitures": {"key": "forfeiture_id", "counter": "/ticket_seq"},
        "/tests": {"key": "test_id", "counter": "/ticket_seq"},
        "/statements": {"key": "statement_id", "counter": "/ticket_seq"},
        "/qdros": {"key": "qdro_id", "counter": "/ticket_seq"},
    },
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Domain invariants over author edits.

    Seed may establish identity and baseline history; Advance may add external
    effects but never user outcomes or identity.
    """
    # Clock ownership — only the host advances current_time.
    before_ct = before.get("current_time")
    after_ct = after.get("current_time")
    if before_ct is not None and after_ct is not None and before_ct != after_ct:
        raise ValueError(
            f"current_time is runtime-owned: {before_ct} -> {after_ct} is not a "
            "permitted author edit (clock advanced only by the host)."
        )

    if mode == "advance":
        # Identity and primary keys must not change.
        before_parts = before.get("participants", {}) or {}
        after_parts = after.get("participants", {}) or {}
        for pid, before_pp in before_parts.items():
            after_pp = after_parts.get(pid)
            if after_pp is None:
                continue
            for ident_field in ("participant_id", "plan_id", "date_of_birth", "hire_date", "ssn_tail"):
                b_val = before_pp.get(ident_field)
                a_val = after_pp.get(ident_field)
                if b_val is not None and b_val != a_val:
                    raise ValueError(
                        f"Advance author must not alter identity field {ident_field} of "
                        f"participant {pid}: {b_val!r} -> {a_val!r}."
                    )

        before_accts = before.get("accounts", {}) or {}
        after_accts = after.get("accounts", {}) or {}
        for aid, before_ac in before_accts.items():
            after_ac = after_accts.get(aid)
            if after_ac is None:
                continue
            for ident_field in ("account_id", "participant_id", "plan_id"):
                b_val = before_ac.get(ident_field)
                a_val = after_ac.get(ident_field)
                if b_val is not None and b_val != a_val:
                    raise ValueError(
                        f"Advance author must not alter identity field {ident_field} of account {aid}."
                    )

    # Plan is reference/immutable data.
    before_plans = before.get("plans", {}) or {}
    after_plans = after.get("plans", {}) or {}
    if before_plans and after_plans and before_plans != after_plans:
        raise ValueError("Plan documents are immutable: plans must not differ between author states.")

    # Reference tables are immutable.
    before_ref = before.get("reference_tables", {}) or {}
    after_ref = after.get("reference_tables", {}) or {}
    if before_ref and after_ref and before_ref != after_ref:
        raise ValueError("reference_tables are immutable and must not be modified by authors.")


DATABASE_SCHEMA = [
    DeskProfile, Plan, DeferralElection, SourceBalance, Participant, Account, ContributionBatch,
    Contribution, Remittance, Loan, Distribution, Forfeiture, TestResult, Statement,
    ReferenceTable, QdroDocument, MainModel,
]


# ---------------------------------------------------------------------------
# Seed data
# ---------------------------------------------------------------------------

def _seed_reference(m: MainModel) -> None:
    m.reference_tables = _reference_tables()
    m.plans = {p.plan_id: p for p in [Plan()]}


def _all_ids(m: MainModel) -> List[str]:
    out = []
    for col in (m.participants, m.accounts, m.batches, m.contributions, m.remittances,
                m.loans, m.distributions, m.forfeitures, m.tests, m.statements, m.qdros):
        out.extend(col.keys())
    return out


def _new_id(m: MainModel, prefix: str) -> str:
    """Issue a new opaque id with a human prefix and a non-colliding ticket suffix."""
    used = set(_all_ids(m))
    while True:
        m.ticket_seq += 1
        cand = f"{prefix}_ticket_{m.ticket_seq:08d}"
        if cand not in used:
            # Also accept deterministic 'tNNNN' style ids in used set
            return cand


def _seed_participant(m: MainModel, pid: str, first: str, last: str, ssn: str,
                      dob: str, hire: str, elec_pre: float, elec_roth: float,
                      vested_years: float, hce: bool, eligibility: Optional[str],
                      last_pay: Optional[str]) -> None:
    tod = _parse_d(m.current_time[:10])
    age = _age_on(_parse_d(dob), tod)
    rmd_reached = _age_on(_parse_d(dob), date(tod.year - 1, 12, 31)) >= m.profile.rmd_age
    now = m.current_time
    part = Participant(
        participant_id=pid, plan_id="plan_01JQA7W3L9Z2", ssn_tail=ssn, first_name=first,
        last_name=last, date_of_birth=dob, hire_date=hire, eligibility_date=eligibility,
        status="ACTIVE", years_of_vesting_service=vested_years, hce=hce, age=age,
        rmd_age_reached=rmd_reached,
        deferral_election=DeferralElection(pre_tax_pct=elec_pre, roth_pct=elec_roth,
                                           catch_up_flag=False, effective_date="2025-01-01"),
        last_pay_date=last_pay, created_at=now, updated_at=now,
    )
    acct = Account(account_id=f"acct_{pid}", participant_id=pid, plan_id="plan_01JQA7W3L9Z2",
                   sources={}, vested_balance_usd=0.0, total_balance_usd=0.0,
                   loan_outstanding_usd=0.0, hardship_distributable=False,
                   created_at=None, updated_at=None)
    m.participants[pid] = part
    m.accounts[acct.account_id] = acct


def _seed(m: MainModel) -> None:
    _seed_reference(m)
    now = m.current_time
    # Ana Rivera - participant with account balances, pre-tax, employer match, rollover
    pid = "part_01JQX8K2RTF4"
    _seed_participant(m, pid, "Ana", "Rivera", "4321", "1976-04-12", "2019-02-04",
                      6.0, 2.0, 6.0, False, "2019-08-01", "2025-07-11")
    acct = m.accounts[f"acct_{pid}"]
    acct.sources = {
        "PRE_TAX_401K": SourceBalance(balance_usd=14520.34, vested_usd=14520.34),
        "EMPLOYER_MATCH": SourceBalance(balance_usd=6230.11, vested_usd=3110.55),
        "ROLLOVER": SourceBalance(balance_usd=11200.00, vested_usd=11200.00),
    }
    acct.vested_balance_usd = 14520.34 + 3110.55 + 11200.00
    acct.total_balance_usd = 14520.34 + 6230.11 + 11200.00
    acct.hardship_distributable = True

    # A few more participants for ADP/ACP testing
    extra = [
        ("part_01JQX8K2RTF5", "Bob", "Smith", "1122", "1980-03-10", "2010-06-01", 8.0, 0.0, 12.0, False, "2011-01-01", "2025-07-11"),
        ("part_01JQX8K2RTF6", "Carla", "Diaz", "3344", "1972-08-20", "2005-01-15", 5.0, 3.0, 15.0, False, "2006-01-01", "2025-07-11"),
        ("part_01JQX8K2RTF7", "David", "Lee", "5566", "1970-01-05", "2008-11-20", 10.0, 0.0, 20.0, True, "2009-07-01", "2025-07-11"),
        ("part_01JQX8K2RTF8", "Eve", "Nguyen", "7788", "1950-04-01", "1995-03-03", 4.0, 0.0, 30.0, False, "1996-01-01", "2025-06-27"),
    ]
    for e in extra:
        pid2, f, l, s, dob, hire, pre, roth, yrs, hce, elig, lp = e
        _seed_participant(m, pid2, f, l, s, dob, hire, pre, roth, yrs, hce, elig, lp)
        ac2 = m.accounts[f"acct_{pid2}"]
        ac2.sources = {
            "PRE_TAX_401K": SourceBalance(balance_usd=42000.00, vested_usd=42000.00),
            "EMPLOYER_MATCH": SourceBalance(balance_usd=15000.00, vested_usd=15000.00),
        }
        ac2.vested_balance_usd = 57000.00
        ac2.total_balance_usd = 57000.00
        ac2.hardship_distributable = True

    # One RMD-age participant (age 75+)
    pid_rmd = "part_01JQX8K2RTF9"
    _seed_participant(m, pid_rmd, "Frank", "Owens", "9900", "1948-06-15", "1990-02-01",
                      6.0, 0.0, 40.0, False, "1991-01-01", "2025-07-11")
    ac_rmd = m.accounts[f"acct_{pid_rmd}"]
    ac_rmd.sources = {
        "PRE_TAX_401K": SourceBalance(balance_usd=120000.00, vested_usd=120000.00),
        "EMPLOYER_MATCH": SourceBalance(balance_usd=30000.00, vested_usd=30000.00),
        "ROLLOVER": SourceBalance(balance_usd=20000.00, vested_usd=20000.00),
    }
    ac_rmd.vested_balance_usd = 170000.00
    ac_rmd.total_balance_usd = 170000.00
    ac_rmd.hardship_distributable = True


# ---------------------------------------------------------------------------
# Environment
# ---------------------------------------------------------------------------

class RetirementPlanDesk:
    def __init__(self, config: dict):
        self.config = MainModel(**config)
        if not self.config.reference_tables:
            _seed(self.config)

    # -- helpers ------------------------------------------------------------

    def _today_str(self) -> str:
        return self.config.current_time[:10]

    def _today(self) -> date:
        return _parse_d(self.config.current_time[:10])

    def _now(self) -> str:
        return self.config.current_time

    def _holidays(self) -> List[str]:
        return self.config.profile.business_day_holidays

    def _plan(self, plan_id: str) -> Plan:
        plan = self.config.plans.get(plan_id)
        if plan is None:
            raise ValueError(f"Unknown plan {plan_id}")
        return plan

    def _account_for(self, participant_id: str) -> Account:
        for acct in self.config.accounts.values():
            if acct.participant_id == participant_id:
                return acct
        raise ValueError(f"No account for participant {participant_id}")

    def _limit(self) -> dict:
        yr = self.config.profile.limit_year
        for row in self.config.reference_tables["limit_year"].data:
            if row.get("limit_year") == yr:
                return row
        raise ValueError(f"No limit_year row for {yr}")

    def _error(self, code: str, message: str, param=None) -> dict:
        return {
            "error": {
                "type": "invalid_request_error",
                "code": code,
                "message": message,
                "param": param,
                "request_id": f"req_{self.config.request_seq:08d}",
            }
        }

    def _req_id(self) -> str:
        self.config.request_seq += 1
        return f"req_{self.config.request_seq:08d}"

    def _vested_pct(self, plan: Plan, years: float) -> float:
        table = plan.vesting_schedule.get("table", {})
        if plan.vesting_schedule.get("type") == "IMMEDIATE":
            return 100.0
        # Find the highest threshold <= years
        best = 0.0
        for k, v in table.items():
            if float(k) <= years:
                best = max(best, float(v))
        return best

    def _deferral_year(self, payroll_date: str) -> int:
        return _parse_d(payroll_date).year

    def _running_deferral(self, participant_id: str, year: int) -> float:
        total = 0.0
        for c in self.config.contributions.values():
            if c.participant_id != participant_id:
                continue
            b = self.config.batches.get(c.batch_id)
            if b is None or self._deferral_year(b.payroll_date) != year:
                continue
            if c.status == "REJECTED":
                continue
            if c.source in ("PRE_TAX_401K", "ROTH_401K", "CATCH_UP"):
                total += c.gross_amount_usd
        return total

    def _running_additions(self, participant_id: str, year: int) -> float:
        total = 0.0
        for c in self.config.contributions.values():
            if c.participant_id != participant_id:
                continue
            b = self.config.batches.get(c.batch_id)
            if b is None or self._deferral_year(b.payroll_date) != year:
                continue
            if c.status == "REJECTED":
                continue
            total += c.gross_amount_usd
        return total

    def _match_amount(self, plan: Plan, deferral_usd: float) -> float:
        """Compute employer match for a participant given their elective deferral in this batch."""
        f = plan.match_formula
        ftype = f.get("type")
        if ftype == "MATCH_NONE":
            return 0.0
        if ftype == "SAFE_HARBOR_BASIC":
            # 100% up to 3%, then 50% of 3-5%. cap_pct is the deferral cap (5).
            cap = float(f.get("cap_pct", 5.0))
            # We need the participant's deferral percent to compute; but here we
            # receive money amount. Approximation per guidelines: use the
            # participant election percent against the deferral_usd. Instead the
            # tool computes match from participant's deferral pct.
            return 0.0  # overridden in tool
        if ftype == "SAFE_HARBOR_ENHANCED":
            return 0.0
        # DOLLAR_PERCENT: match_pct of deferral up to cap_pct
        pct = float(f.get("match_pct", 0.0))
        cap = float(f.get("cap_pct", 0.0))
        matched_base = min(deferral_usd, cap)
        return matched_base * pct / 100.0

    # -- 1. Discovery -------------------------------------------------------

    @tool
    def get_desk_profile(self) -> dict:
        """Return the desk profile singleton.

        Returns:
            Dictionary with desk identity, plans, today, limits, and policy windows.
        """
        p = self.config.profile
        return {
            "desk_id": p.desk_id,
            "recordkeeper_name": p.recordkeeper_name,
            "default_currency": p.default_currency,
            "plans": list(p.plans),
            "today": self._today_str(),
            "business_day_holidays": list(p.business_day_holidays),
            "limit_year": p.limit_year,
            "rmd_age": p.rmd_age,
            "policy_windows": dict(p.policy_windows),
        }

    # -- 2. Reference -------------------------------------------------------

    @tool
    def get_reference_data(self, table: str, query: Optional[str] = None, limit: int = 20) -> dict:
        """Return a shipped reference table.

        Args:
            table: Reference table name.
            query: Optional filter on code/key.
            limit: Max rows to return.

        Returns:
            List envelope with matching rows.
        """
        ref = self.config.reference_tables.get(table)
        if ref is None:
            # The closed vocabulary is the set of shipped tables; name every one of
            # them so the caller can discover the valid set from the refusal itself.
            valid_tables = _reference_tables().keys()
            return self._error(
                "invalid_table",
                "Unknown reference table. Valid tables: " + ", ".join(valid_tables) + ".",
                "table",
            )
        data = []
        for row in ref.data:
            if query is None:
                data.append(row)
            else:
                key = row.get("code") or row.get("limit_year") or row.get("age")
                if str(key) == str(query) or str(key).startswith(str(query)):
                    data.append(row)
        data = data[:limit]
        return {"object": "list", "data": data, "has_more": len(data) > limit, "total_count": len(data)}

    # -- 3. Plans -----------------------------------------------------------

    @tool
    def list_plans(self, status: Optional[str] = None, limit: int = 50, offset: int = 0) -> dict:
        """List plans with optional status filter.

        Args:
            status: ACTIVE or TERMINATED filter.
            limit: Page size.
            offset: Page offset.

        Returns:
            Paginated plan summaries.
        """
        if status is not None and status not in ("ACTIVE", "TERMINATED"):
            return self._error("invalid_status", "Unknown plan status.", "status")
        plans = [p for p in self.config.plans.values() if status is None or p.plan_status == status]
        plans = sorted(plans, key=lambda p: p.plan_id)
        items = [{
            "plan_id": p.plan_id, "employer_name": p.employer_name, "ein": p.ein,
            "plan_year_start": p.plan_year_start, "plan_year_end": p.plan_year_end,
            "plan_status": p.plan_status,
        } for p in plans]
        page = items[offset:offset + limit]
        return {"object": "list", "data": page, "has_more": offset + limit < len(items), "total_count": len(items)}

    @tool
    def get_plan(self, plan_id: str) -> dict:
        """Read one plan.

        Args:
            plan_id: Plan locator.

        Returns:
            Full plan object.
        """
        plan = self.config.plans.get(plan_id)
        if plan is None:
            return self._error("not_found", "Plan not found.", "plan_id")
        return plan.model_dump()

    # -- 4. Participants ----------------------------------------------------

    @tool
    def list_participants(self, plan_id: str, status: Optional[str] = None, hce: Optional[bool] = None,
                          enrolled_only: Optional[bool] = None, aged_for_rmd: Optional[bool] = None,
                          term_date_from: Optional[str] = None, limit: int = 50, offset: int = 0) -> dict:
        """List participants with filters.

        Args:
            plan_id: Plan filter.
            status: Participant status filter.
            hce: Filter on HCE flag.
            enrolled_only: Only participants with an eligibility_date.
            aged_for_rmd: Only participants with rmd_age_reached.
            term_date_from: Only participants terminated on or after this date.
            limit: Page size.
            offset: Page offset.

        Returns:
            Paginated participant summaries.
        """
        if self.config.plans.get(plan_id) is None:
            return self._error("invalid_plan", "Unknown plan.", "plan_id")
        if status is not None and status not in ("ACTIVE", "TERMINATED", "REHIRED"):
            return self._error("invalid_status", "Unknown participant status.", "status")
        parts = []
        for p in self.config.participants.values():
            if p.plan_id != plan_id:
                continue
            if status is not None and p.status != status:
                continue
            if hce is not None and p.hce != hce:
                continue
            if enrolled_only and not p.eligibility_date:
                continue
            if aged_for_rmd and not p.rmd_age_reached:
                continue
            if term_date_from:
                try:
                    tdf = _parse_d(term_date_from)
                except ValueError:
                    return self._error("invalid_request", "Invalid term_date_from.", "term_date_from")
                if not p.termination_date or _parse_d(p.termination_date) < tdf:
                    continue
            parts.append(p)
        parts = sorted(parts, key=lambda p: p.participant_id)
        items = [{
            "participant_id": p.participant_id, "plan_id": p.plan_id, "first_name": p.first_name,
            "last_name": p.last_name, "status": p.status, "hce": p.hce, "age": p.age,
            "rmd_age_reached": p.rmd_age_reached,
        } for p in parts]
        page = items[offset:offset + limit]
        return {"object": "list", "data": page, "has_more": offset + limit < len(items), "total_count": len(items)}

    @tool
    def get_participant(self, participant_id: str) -> dict:
        """Read one participant with account.

        Args:
            participant_id: Participant locator.

        Returns:
            Full participant with account sources.
        """
        p = self.config.participants.get(participant_id)
        if p is None:
            return self._error("not_found", "Participant not found.", "participant_id")
        acct = self._account_for(participant_id)
        loans = [l for l in self.config.loans.values() if l.participant_id == participant_id]
        return {
            "participant_id": p.participant_id,
            "plan_id": p.plan_id,
            "ssn_tail": p.ssn_tail,
            "first_name": p.first_name,
            "last_name": p.last_name,
            "date_of_birth": p.date_of_birth,
            "hire_date": p.hire_date,
            "rehire_date": p.rehire_date,
            "eligibility_date": p.eligibility_date,
            "status": p.status,
            "termination_date": p.termination_date,
            "years_of_vesting_service": p.years_of_vesting_service,
            "hce": p.hce,
            "age": p.age,
            "rmd_age_reached": p.rmd_age_reached,
            "deferral_election": p.deferral_election.model_dump(),
            "last_pay_date": p.last_pay_date,
            "account": {
                "account_id": acct.account_id,
                "sources": {k: {"balance_usd": v.balance_usd, "vested_usd": v.vested_usd} for k, v in acct.sources.items()},
                "vested_balance_usd": acct.vested_balance_usd,
                "total_balance_usd": acct.total_balance_usd,
                "loan_outstanding_usd": acct.loan_outstanding_usd,
                "hardship_distributable": acct.hardship_distributable,
            },
            "loans": [{k: getattr(l, k) for k in (
                "loan_id", "principal_usd", "status", "unpaid_principal_usd", "origination_date",
                "interest_rate_pct", "term_months", "payment_frequency", "last_repayment_date")} for l in sorted(loans, key=lambda x: x.loan_id)],
            "created_at": p.created_at,
            "updated_at": p.updated_at,
        }

    @tool
    def enroll_participant(self, plan_id: str, ssn_tail: str, first_name: str, last_name: str,
                           date_of_birth: str, hire_date: str, deferral_election: dict) -> dict:
        """Enroll a new participant.

        Args:
            plan_id: Plan to enroll into.
            ssn_tail: Last four digits of SSN.
            first_name: First name.
            last_name: Last name.
            date_of_birth: ISO birth date.
            hire_date: ISO hire date.
            deferral_election: dict with pre_tax_pct, roth_pct, catch_up_flag.

        Returns:
            The enrolled participant.
        """
        plan = self.config.plans.get(plan_id)
        if plan is None:
            return self._error("invalid_plan", "Unknown plan.", "plan_id")
        if not isinstance(ssn_tail, str) or len(ssn_tail) != 4 or not ssn_tail.isdigit():
            return self._error("invalid_request", "ssn_tail must be 4 digits.", "ssn_tail")
        try:
            dob = _parse_d(date_of_birth)
            hire = _parse_d(hire_date)
        except ValueError:
            return self._error("invalid_request", "Invalid date format.", "hire_date")
        if hire > self._today():
            return self._error("invalid_request", "hire_date cannot be in the future.", "hire_date")
        if dob >= hire:
            return self._error("invalid_request", "date_of_birth must precede hire_date.", "date_of_birth")

        elig = plan.eligibility
        service_months = int(elig.get("service_months", 0))
        age_years = int(elig.get("age_years", 0))
        entry_semiannual = bool(elig.get("entry_semiannual", False))
        tod = self._today()
        age = _age_on(dob, tod)

        # eligibility date = first entry date on or after satisfying service+age
        service_date = hire + timedelta(days=30 * service_months)
        age_date = date(dob.year + age_years, dob.month, dob.day)
        met_date = max(service_date, age_date)

        # compute first entry date >= met_date
        entry_date = met_date
        if entry_semiannual:
            if met_date <= date(met_date.year, 1, 1):
                entry_date = date(met_date.year, 1, 1)
            elif met_date <= date(met_date.year, 7, 1):
                entry_date = date(met_date.year, 7, 1)
            else:
                entry_date = date(met_date.year + 1, 1, 1)
        else:
            entry_date = met_date

        if age < age_years or entry_date > tod:
            return self._error("ineligible_for_enrollment",
                               "Participant does not meet plan eligibility requirements.", "hire_date")

        pre = float(deferral_election.get("pre_tax_pct", 0.0) or 0.0)
        roth = float(deferral_election.get("roth_pct", 0.0) or 0.0)
        catch = bool(deferral_election.get("catch_up_flag", False))
        max_elec = float(plan.def_election_limits.get("max_elective_pct", 50.0))
        if pre < 0 or roth < 0 or pre + roth > max_elec:
            return self._error("over_402g_limit", f"Election exceeds max elective {max_elec}%.", "deferral_election")

        hce = False
        new_id = _new_id(self.config, "part")
        rmd_reached = _age_on(dob, date(tod.year - 1, 12, 31)) >= self.config.profile.rmd_age
        now = self._now()
        part = Participant(
            participant_id=new_id, plan_id=plan_id, ssn_tail=ssn_tail, first_name=first_name,
            last_name=last_name, date_of_birth=_fmt_d(dob), hire_date=_fmt_d(hire),
            eligibility_date=_fmt_d(entry_date), status="ACTIVE", years_of_vesting_service=0.0,
            hce=hce, age=age, rmd_age_reached=rmd_reached,
            deferral_election=DeferralElection(pre_tax_pct=pre, roth_pct=roth, catch_up_flag=catch,
                                               effective_date=self._today_str()),
            last_pay_date=None, created_at=now, updated_at=now,
        )
        acct = Account(account_id=f"acct_{new_id}", participant_id=new_id, plan_id=plan_id,
                       sources={}, vested_balance_usd=0.0, total_balance_usd=0.0,
                       loan_outstanding_usd=0.0, hardship_distributable=bool(plan.hardship_eligible),
                       created_at=None, updated_at=None)
        self.config.participants[part.participant_id] = part
        self.config.accounts[acct.account_id] = acct
        return self.get_participant(new_id)

    @tool
    def update_deferral_election(self, participant_id: str, pre_tax_pct: Optional[float] = None,
                                 roth_pct: Optional[float] = None, catch_up_flag: Optional[bool] = None,
                                 effective_date: Optional[str] = None) -> dict:
        """Amend a participant's deferral election.

        Args:
            participant_id: Participant.
            pre_tax_pct: New pre-tax percent.
            roth_pct: New Roth percent.
            catch_up_flag: Whether catch-up applies.
            effective_date: ISO effective date.

        Returns:
            Updated election.
        """
        p = self.config.participants.get(participant_id)
        if p is None:
            return self._error("not_found", "Participant not found.", "participant_id")
        if effective_date is not None:
            try:
                _parse_d(effective_date)
            except ValueError:
                return self._error("invalid_request", "Invalid effective_date.", "effective_date")
        new_pre = p.deferral_election.pre_tax_pct if pre_tax_pct is None else float(pre_tax_pct)
        new_roth = p.deferral_election.roth_pct if roth_pct is None else float(roth_pct)
        new_catch = p.deferral_election.catch_up_flag if catch_up_flag is None else bool(catch_up_flag)
        if new_pre < 0 or new_roth < 0:
            return self._error("invalid_request", "Deferral percents must be non-negative.", "pre_tax_pct")
        plan = self._plan(p.plan_id)
        max_elec = float(plan.def_election_limits.get("max_elective_pct", 50.0))
        if p.hce:
            # HCE cannot exceed 402(g) threshold; simulated by percent cap
            if new_pre + new_roth > max_elec:
                return self._error("over_402g_limit",
                                   "Election would exceed the §402(g) deferral limit for an HCE.", "pre_tax_pct")
        if new_pre + new_roth > max_elec:
            return self._error("over_402g_limit", f"Election exceeds max elective {max_elec}%.", "pre_tax_pct")
        e = p.deferral_election
        e.pre_tax_pct = new_pre
        e.roth_pct = new_roth
        e.catch_up_flag = new_catch
        e.effective_date = effective_date or self._today_str()
        p.deferral_election = e
        p.updated_at = self._now()
        return {"participant_id": participant_id, "deferral_election": e.model_dump()}

    # -- 5. Contributions ---------------------------------------------------

    @tool
    def record_contribution_batch(self, plan_id: str, payroll_date: str, pay_period_end: str,
                                  contributions: list) -> dict:
        """Import a payroll contribution batch.

        Args:
            plan_id: Plan.
            payroll_date: Otherwise-payable date.
            pay_period_end: End of pay period.
            contributions: list of contribution lines.

        Returns:
            Batch with per-participant contributions.
        """
        plan = self.config.plans.get(plan_id)
        if plan is None:
            return self._error("invalid_plan", "Unknown plan.", "plan_id")
        try:
            pay_date = _parse_d(payroll_date)
            ppe = _parse_d(pay_period_end)
        except ValueError:
            return self._error("invalid_request", "Invalid date.", "payroll_date")
        if ppe >= pay_date:
            return self._error("invalid_request", "pay_period_end must precede payroll_date.", "pay_period_end")
        if not contributions:
            return self._error("invalid_request", "contributions list is empty.", "contributions")

        year = pay_date.year
        # Validate all lines before any write
        for line in contributions:
            if not isinstance(line, dict):
                return self._error("invalid_request",
                                   "Each contribution must be an object with participant_id, type, source, and gross_amount_usd.", "contributions")
            gross = float(line.get("gross_amount_usd", 0.0))
            if gross < 0:
                return self._error("invalid_request", "gross_amount_usd must be non-negative.", "gross_amount_usd")
            pid = line.get("participant_id")
            if self.config.participants.get(pid) is None:
                return self._error("not_found", f"Unknown participant {pid}", "participant_id")
        limit = self._limit()
        deferral_by_participant: Dict[str, float] = {}
        elective_deferral_cap = float(limit["elective_deferral"])
        catch_up_cap = float(limit["catch_up"])
        additions_cap = float(limit["annual_additions_415c"])

        in_batch_deferral: Dict[str, float] = {}
        in_batch_additions: Dict[str, float] = {}
        batch_id = _new_id(self.config, "batch")
        match_plan = plan.match_formula
        ftype = match_plan.get("type")
        batch_match_pct = float(match_plan.get("match_pct", 0.0))
        batch_cap_pct = float(match_plan.get("cap_pct", 0.0))

        match_by_participant: Dict[str, float] = {}
        created = []
        total_elective = 0.0
        total_match = 0.0
        total_employer = 0.0

        for line in contributions:
            pid = line.get("participant_id")
            ptype = line.get("type")
            source = line.get("source")
            gross = float(line.get("gross_amount_usd", 0.0))
            # validate participant exists
            part = self.config.participants.get(pid)
            if part is None:
                return self._error("not_found", f"Unknown participant {pid}", "participant_id")
            acct = self._account_for(pid)
            now = self._now()

            if gross == 0:
                # zero elective line -> rejected OVER_402G (per example), but only for deferral sources
                if source in ("PRE_TAX_401K", "ROTH_401K", "CATCH_UP"):
                    cid = _new_id(self.config, "contr")
                    created.append(Contribution(
                        contribution_id=cid, batch_id=batch_id, plan_id=plan_id, participant_id=pid,
                        account_id=acct.account_id, source=source, type=ptype, gross_amount_usd=0.0,
                        annual_additions_current=self._running_additions(pid, year),
                        annual_deferral_current=self._running_deferral(pid, year),
                        status="REJECTED", rejected_reason="OVER_402G"))
                    continue

            # §402(g) check for elective deferrals
            if source in ("PRE_TAX_401K", "ROTH_401K", "CATCH_UP"):
                running_d = self._running_deferral(pid, year) + in_batch_deferral.get(pid, 0.0)
                if source == "CATCH_UP":
                    cap = catch_up_cap
                else:
                    cap = elective_deferral_cap
                if running_d + gross > cap:
                    cid = _new_id(self.config, "contr")
                    created.append(Contribution(
                        contribution_id=cid, batch_id=batch_id, plan_id=plan_id, participant_id=pid,
                        account_id=acct.account_id, source=source, type=ptype, gross_amount_usd=gross,
                        annual_additions_current=self._running_additions(pid, year),
                        annual_deferral_current=running_d,
                        status="REJECTED", rejected_reason="OVER_402G"))
                    continue

            # §415(c) check
            running_a = self._running_additions(pid, year) + in_batch_additions.get(pid, 0.0)
            if running_a + gross > additions_cap:
                cid = _new_id(self.config, "contr")
                created.append(Contribution(
                    contribution_id=cid, batch_id=batch_id, plan_id=plan_id, participant_id=pid,
                    account_id=acct.account_id, source=source, type=ptype, gross_amount_usd=gross,
                    annual_additions_current=running_a,
                    annual_deferral_current=self._running_deferral(pid, year),
                    status="REJECTED", rejected_reason="EXCEEDS_415C"))
                continue

            # accepted elective
            if source in ("PRE_TAX_401K", "ROTH_401K", "CATCH_UP"):
                total_elective += gross
                # credit source
                src_key = "PRE_TAX_401K" if source == "PRE_TAX_401K" else (
                    "ROTH_401K" if source == "ROTH_401K" else "CATCH_UP")
                if src_key not in acct.sources:
                    acct.sources[src_key] = SourceBalance()
                acct.sources[src_key].balance_usd += gross
                acct.sources[src_key].vested_usd += gross
                acct.total_balance_usd += gross
                acct.vested_balance_usd += gross
                acct.hardship_distributable = True
                # track deferral for match
                deferral_by_participant[pid] = deferral_by_participant.get(pid, 0.0) + gross

            cid = _new_id(self.config, "contr")
            new_deferral_current = self._running_deferral(pid, year)
            new_additions_current = self._running_additions(pid, year)
            in_batch_additions[pid] = in_batch_additions.get(pid, 0.0) + gross
            if source in ("PRE_TAX_401K", "ROTH_401K", "CATCH_UP"):
                in_batch_deferral[pid] = in_batch_deferral.get(pid, 0.0) + gross
            created.append(Contribution(
                contribution_id=cid, batch_id=batch_id, plan_id=plan_id, participant_id=pid,
                account_id=acct.account_id, source=source, type=ptype, gross_amount_usd=gross,
                annual_additions_current=new_additions_current,
                annual_deferral_current=new_deferral_current,
                status="PENDING_REMITTANCE"))

        # Compute match per participant on accepted elective deferrals
        for pid, deferral_usd in deferral_by_participant.items():
            part = self.config.participants[pid]
            acct = self._account_for(pid)
            elec_pct_total = part.deferral_election.pre_tax_pct + part.deferral_election.roth_pct
            if ftype == "MATCH_NONE":
                paid = 0.0
            elif ftype in ("SAFE_HARBOR_BASIC", "SAFE_HARBOR_ENHANCED"):
                # Safe harbor: match up to match_cap_pct of comp; approximate via deferral
                paid = _safe_harbor_match(elec_pct_total, deferral_usd,
                                          float(match_plan.get("cap_pct", 5.0)))
            else:  # DOLLAR_PERCENT
                matched = min(deferral_usd, float(match_plan.get("cap_pct", 0.0)))
                paid = matched * float(match_plan.get("match_pct", 0.0)) / 100.0
            if paid > 0:
                total_match += paid
                src_key = "EMPLOYER_MATCH"
                if src_key not in acct.sources:
                    acct.sources[src_key] = SourceBalance()
                acct.sources[src_key].balance_usd += paid
                vested_pct = self._vested_pct(plan, part.years_of_vesting_service)
                acct.sources[src_key].vested_usd += paid * vested_pct / 100.0
                acct.total_balance_usd += paid
                acct.vested_balance_usd += paid * vested_pct / 100.0
                cid = _new_id(self.config, "contr")
                in_batch_additions[pid] = in_batch_additions.get(pid, 0.0) + paid
                created.append(Contribution(
                    contribution_id=cid, batch_id=batch_id, plan_id=plan_id, participant_id=pid,
                    account_id=acct.account_id, source="EMPLOYER_MATCH", type="EMPLOYER_MATCH",
                    gross_amount_usd=paid,
                    annual_additions_current=self._running_additions(pid, year),
                    annual_deferral_current=self._running_deferral(pid, year),
                    status="PENDING_REMITTANCE"))

        # remittance deadline
        rule = plan.contribution_remittance_rule
        if rule == "SMALL_PLAN_7BD":
            deadline = _add_business_days(pay_date, 7, self._holidays())
        else:
            deadline = _15th_business_day_following_month(pay_date, self._holidays())

        batch = ContributionBatch(
            batch_id=batch_id, plan_id=plan_id, payroll_date=_fmt_d(pay_date),
            pay_period_end=_fmt_d(ppe), total_elective_usd=total_elective,
            total_match_usd=total_match, total_employer_usd=total_employer,
            remittance_deadline=_fmt_d(deadline), status="PENDING_REMITTANCE",
            contributions_count=len(created))
        self.config.batches[batch.batch_id] = batch
        for c in created:
            self.config.contributions[c.contribution_id] = c
        # update participant last_pay_date
        for pid in deferral_by_participant:
            self.config.participants[pid].last_pay_date = _fmt_d(pay_date)
            self.config.participants[pid].updated_at = self._now()
        # mark account vested/total already done
        return {
            "batch_id": batch.batch_id,
            "plan_id": plan_id,
            "payroll_date": _fmt_d(pay_date),
            "pay_period_end": _fmt_d(ppe),
            "remittance_deadline": batch.remittance_deadline,
            "remittance_rule": rule,
            "total_elective_usd": total_elective,
            "total_match_usd": total_match,
            "total_employer_usd": total_employer,
            "status": batch.status,
            "contributions_count": batch.contributions_count,
            "contributions": [{
                "contribution_id": c.contribution_id, "participant_id": c.participant_id,
                "source": c.source, "type": c.type, "gross_amount_usd": c.gross_amount_usd,
                "annual_deferral_current": c.annual_deferral_current,
                "annual_additions_current": c.annual_additions_current,
                "status": c.status,
                **(dict(rejected_reason=c.rejected_reason) if c.rejected_reason else {}),
            } for c in created],
        }

    @tool
    def list_contributions(self, plan_id: Optional[str] = None, participant_id: Optional[str] = None,
                           batch_id: Optional[str] = None, status: Optional[str] = None,
                           payroll_date_from: Optional[str] = None, payroll_date_to: Optional[str] = None,
                           limit: int = 50, offset: int = 0) -> dict:
        """List contribution lines.

        Args:
            plan_id: Plan filter.
            participant_id: Participant filter.
            batch_id: Batch filter.
            status: Status filter.
            payroll_date_from: Lower payroll-date bound.
            payroll_date_to: Upper payroll-date bound.
            limit: Page size.
            offset: Page offset.

        Returns:
            Paginated contributions.
        """
        if status is not None and status not in ("PENDING_REMITTANCE", "REMITTED", "REJECTED"):
            return self._error("invalid_status", "Unknown contribution status.", "status")
        rows = []
        for c in sorted(self.config.contributions.values(), key=lambda x: x.contribution_id):
            if plan_id is not None and c.plan_id != plan_id:
                continue
            if participant_id is not None and c.participant_id != participant_id:
                continue
            if batch_id is not None and c.batch_id != batch_id:
                continue
            if status is not None and c.status != status:
                continue
            b = self.config.batches.get(c.batch_id)
            pd = _parse_d(b.payroll_date) if b else None
            if payroll_date_from:
                try:
                    pdf = _parse_d(payroll_date_from)
                except ValueError:
                    return self._error("invalid_request", "Invalid payroll_date_from.", "payroll_date_from")
                if pd and pd < pdf:
                    continue
            if payroll_date_to:
                try:
                    pdt = _parse_d(payroll_date_to)
                except ValueError:
                    return self._error("invalid_request", "Invalid payroll_date_to.", "payroll_date_to")
                if pd and pd > pdt:
                    continue
            rows.append(c)
        items = [{
            "contribution_id": c.contribution_id, "participant_id": c.participant_id,
            "plan_id": c.plan_id, "payroll_date": self.config.batches[c.batch_id].payroll_date,
            "pay_period_end": self.config.batches[c.batch_id].pay_period_end,
            "type": c.type, "source": c.source, "gross_amount_usd": c.gross_amount_usd,
            "batch_id": c.batch_id, "status": c.status,
        } for c in rows]
        page = items[offset:offset + limit]
        return {"object": "list", "data": page, "has_more": offset + limit < len(items), "total_count": len(items)}

    @tool
    def get_contribution(self, contribution_id: str) -> dict:
        """Read one contribution line.

        Args:
            contribution_id: Contribution locator.

        Returns:
            Full contribution line.
        """
        c = self.config.contributions.get(contribution_id)
        if c is None:
            return self._error("not_found", "Contribution not found.", "contribution_id")
        return c.model_dump()

    @tool
    def record_trust_remittance(self, batch_id: str, funds_transferred_on: str) -> dict:
        """Settle a batch into the plan trust.

        Args:
            batch_id: Batch to remit.
            funds_transferred_on: Actual trust-transfer date.

        Returns:
            The Remittance.
        """
        batch = self.config.batches.get(batch_id)
        if batch is None:
            return self._error("not_found", "Batch not found.", "batch_id")
        if batch.status != "PENDING_REMITTANCE":
            return self._error("batch_already_remitted", "Batch is already remitted.", "batch_id")
        try:
            transfer = _parse_d(funds_transferred_on)
        except ValueError:
            return self._error("invalid_request", "Invalid funds_transferred_on.", "funds_transferred_on")
        today = self._today()
        if transfer > today:
            return self._error("invalid_request", "funds_transferred_on cannot be in the future.", "funds_transferred_on")

        deadline = _parse_d(batch.remittance_deadline)
        # business_days_late: business days between deadline and transfer
        if transfer <= deadline:
            bd_late = 0
        else:
            bd_late = _business_days_between(deadline, transfer, self._holidays())
        status = "ON_TIME" if bd_late == 0 else "LATE"

        amount = batch.total_elective_usd + batch.total_match_usd + batch.total_employer_usd
        rem = Remittance(
            remittance_id=_new_id(self.config, "rem"), batch_id=batch_id, plan_id=batch.plan_id,
            payroll_date=batch.payroll_date, funds_transferred_on=_fmt_d(transfer),
            amount_usd=amount, deadline=batch.remittance_deadline,
            business_days_late=bd_late, status=status)
        self.config.remittances[rem.remittance_id] = rem
        batch.status = "REMITTED"
        batch.funds_remitted_on = _fmt_d(transfer)
        for c in self.config.contributions.values():
            if c.batch_id == batch_id and c.status == "PENDING_REMITTANCE":
                c.status = "REMITTED"
        return rem.model_dump()

    @tool
    def list_remittances(self, plan_id: Optional[str] = None, batch_id: Optional[str] = None,
                         status: Optional[str] = None) -> dict:
        """Audit remittances.

        Args:
            plan_id: Plan filter.
            batch_id: Batch filter.
            status: ON_TIME or LATE filter.

        Returns:
            Paginated remittance records.
        """
        if status is not None and status not in ("ON_TIME", "LATE"):
            return self._error("invalid_status", "Unknown remittance status.", "status")
        rows = [r for r in self.config.remittances.values()
                if (plan_id is None or r.plan_id == plan_id)
                and (batch_id is None or r.batch_id == batch_id)
                and (status is None or r.status == status)]
        rows = sorted(rows, key=lambda r: r.remittance_id)
        return {"object": "list", "data": [r.model_dump() for r in rows], "has_more": False, "total_count": len(rows)}

    # -- 6. Vesting ---------------------------------------------------------

    @tool
    def set_vesting_service(self, participant_id: str, years_of_vesting_service: float, as_of: str) -> dict:
        """Set vesting service and re-derive employer vested amounts.

        Args:
            participant_id: Participant.
            years_of_vesting_service: Total credited years.
            as_of: ISO date service credited.

        Returns:
            Updated vesting position.
        """
        p = self.config.participants.get(participant_id)
        if p is None:
            return self._error("not_found", "Participant not found.", "participant_id")
        if years_of_vesting_service < 0:
            return self._error("invalid_service_years", "years_of_vesting_service must be non-negative.", "years_of_vesting_service")
        try:
            _parse_d(as_of)
        except ValueError:
            return self._error("invalid_request", "Invalid as_of.", "as_of")
        plan = self._plan(p.plan_id)
        p.years_of_vesting_service = years_of_vesting_service
        p.updated_at = self._now()
        acct = self._account_for(participant_id)
        vested_pct = self._vested_pct(plan, years_of_vesting_service)
        employer_sources = {"EMPLOYER_MATCH", "EMPLOYER_NON_ELECTIVE", "QNEC", "QMAC"}
        employer_vested = 0.0
        for src, sb in acct.sources.items():
            if src in employer_sources:
                sb.vested_usd = sb.balance_usd * vested_pct / 100.0
                employer_vested += sb.vested_usd
        # recompute vested balance
        vested = 0.0
        for src, sb in acct.sources.items():
            vested += sb.vested_usd
        acct.vested_balance_usd = vested
        return {
            "participant_id": participant_id,
            "years_of_vesting_service": years_of_vesting_service,
            "vested_pct": vested_pct,
            "account_id": acct.account_id,
            "sources": {k: {"balance_usd": v.balance_usd, "vested_usd": v.vested_usd}
                        for k, v in acct.sources.items() if k in employer_sources},
            "vested_balance_usd": acct.vested_balance_usd,
            "total_balance_usd": acct.total_balance_usd,
        }

    @tool
    def apply_forfeiture(self, participant_id: str, source: str, amount_usd: float, reason: str) -> dict:
        """Forfeit non-vested employer money.

        Args:
            participant_id: Participant.
            source: Employer source code.
            amount_usd: Non-vested amount to forfeit.
            reason: Reason.

        Returns:
            Forfeiture ledger effect.
        """
        p = self.config.participants.get(participant_id)
        if p is None:
            return self._error("not_found", "Participant not found.", "participant_id")
        acct = self._account_for(participant_id)
        employer_sources = {"EMPLOYER_MATCH", "EMPLOYER_NON_ELECTIVE", "QNEC", "QMAC"}
        if source not in employer_sources:
            return self._error("invalid_request", "source must be an employer source.", "source")
        sb = acct.sources.get(source)
        if sb is None:
            return self._error("invalid_request", "Source has no balance.", "source")
        non_vested = sb.balance_usd - sb.vested_usd
        if amount_usd < 0 or amount_usd > non_vested + 1e-9:
            return self._error("not_vested_for_distribution",
                               "Amount exceeds the non-vested portion of the source.", "amount_usd")
        sb.balance_usd -= amount_usd
        acct.total_balance_usd -= amount_usd
        # vested stays same
        forfeiture = Forfeiture(
            forfeiture_id=_new_id(self.config, "forf"), participant_id=participant_id,
            account_id=acct.account_id, source=source, amount_usd=amount_usd, reason=reason,
            date=self._today_str())
        self.config.forfeitures[forfeiture.forfeiture_id] = forfeiture
        total_forf = sum(f.amount_usd for f in self.config.forfeitures.values())
        return {
            "forfeiture_id": forfeiture.forfeiture_id,
            "participant_id": participant_id,
            "account_id": acct.account_id,
            "source": source,
            "amount_usd": amount_usd,
            "reason": reason,
            "remaining_source_usd": sb.balance_usd,
            "forfeiture_balance_usd": total_forf,
        }

    # -- 7. Loans -----------------------------------------------------------

    @tool
    def create_participant_loan(self, participant_id: str, principal_usd: float, interest_rate_pct: float,
                                term_months: int = 60, payment_frequency: str = "MONTHLY",
                                origination_date: str = "") -> dict:
        """Originate a participant loan.

        Args:
            participant_id: Borrower.
            principal_usd: Loan principal.
            interest_rate_pct: Annual interest rate.
            term_months: Repayment term.
            payment_frequency: MONTHLY or BIWEEKLY.
            origination_date: ISO origination date.

        Returns:
            The loan.
        """
        p = self.config.participants.get(participant_id)
        if p is None:
            return self._error("not_found", "Participant not found.", "participant_id")
        if principal_usd <= 0 or interest_rate_pct < 0:
            return self._error("invalid_request", "principal and interest_rate must be positive.", "principal_usd")
        try:
            orig = _parse_d(origination_date or self._today_str())
        except ValueError:
            return self._error("invalid_request", "Invalid origination_date.", "origination_date")
        if payment_frequency not in ("MONTHLY", "BIWEEKLY"):
            return self._error("invalid_request", "payment_frequency must be MONTHLY or BIWEEKLY.", "payment_frequency")
        plan = self._plan(p.plan_id)
        lf = plan.loan_features
        if principal_usd < float(lf.get("min_amount_usd", 1000)):
            return self._error("invalid_request", "Principal below plan minimum.", "principal_usd")
        if principal_usd > float(lf.get("max_outstanding_usd", 50000)):
            return self._error("loan_over_50000", "Loan principal exceeds the §72(p) $50k cap.", "principal_usd")

        acct = self._account_for(participant_id)
        vested = acct.vested_balance_usd
        vest_cap = vested * float(lf.get("vest_pct_cap", 50)) / 100.0
        # prior 12-month high outstanding balance
        cutoff = orig - timedelta(days=365)
        high_outstanding = 0.0
        for l in self.config.loans.values():
            if l.participant_id != participant_id:
                continue
            if _parse_d(l.origination_date) >= cutoff:
                high_outstanding = max(high_outstanding, l.principal_usd)
        half_vested_reduced = max(0.0, vest_cap - high_outstanding)
        cap = min(float(lf.get("max_outstanding_usd", 50000)), half_vested_reduced)
        if principal_usd > cap + 1e-9:
            return self._error("loan_over_50pct_vested",
                               "Loan principal exceeds §72(p) 50%-of-vested cap.", "principal_usd")
        # max loans
        active_loans = [l for l in self.config.loans.values()
                        if l.participant_id == participant_id and l.status in ("ACTIVE", "DUE")]
        if len(active_loans) >= int(lf.get("max_loans", 2)):
            return self._error("invalid_request", "Participant has reached the maximum number of loans.", "participant_id")
        if term_months < 1 or term_months > 60:
            return self._error("invalid_request", "term_months must be between 1 and 60.", "term_months")

        vest_pct = (vested / acct.total_balance_usd * 100.0) if acct.total_balance_usd else 100.0
        now = self._now()
        loan = Loan(
            loan_id=_new_id(self.config, "loan"), participant_id=participant_id,
            account_id=acct.account_id, plan_id=p.plan_id, principal_usd=principal_usd,
            origination_date=_fmt_d(orig), vested_balance_at_issue_usd=vested,
            vested_pct_at_issue=round(vest_pct, 2), interest_rate_pct=interest_rate_pct,
            term_months=term_months, payment_frequency=payment_frequency, status="ACTIVE",
            unpaid_principal_usd=principal_usd,
            next_payment_due=_fmt_d(_add_months(orig, 1)) if payment_frequency == "MONTHLY" else _fmt_d(orig + timedelta(days=14)),
            created_at=now, updated_at=now)
        self.config.loans[loan.loan_id] = loan
        acct.loan_outstanding_usd += principal_usd
        return loan.model_dump()

    @tool
    def record_loan_repayment(self, loan_id: str, payment_date: str, principal_paid_usd: float,
                              interest_paid_usd: float) -> dict:
        """Apply a loan repayment.

        Args:
            loan_id: Loan to repay.
            payment_date: ISO repayment date.
            principal_paid_usd: Principal portion.
            interest_paid_usd: Interest portion.

        Returns:
            Updated loan.
        """
        loan = self.config.loans.get(loan_id)
        if loan is None:
            return self._error("not_found", "Loan not found.", "loan_id")
        if loan.status in ("FORECLOSED", "REPAID", "DEFAULT"):
            return self._error("loan_not_active", f"Loan is {loan.status} and cannot accept repayments.", "loan_id")
        if principal_paid_usd < 0 or interest_paid_usd < 0:
            return self._error("invalid_request", "Payments must be non-negative.", "principal_paid_usd")
        try:
            pdate = _parse_d(payment_date)
        except ValueError:
            return self._error("invalid_request", "Invalid payment_date.", "payment_date")
        if principal_paid_usd > loan.unpaid_principal_usd + 1e-9:
            return self._error("invalid_request", "Principal payment exceeds unpaid principal.", "principal_paid_usd")
        acct = self._account_for(loan.participant_id)
        loan.unpaid_principal_usd -= principal_paid_usd
        acct.loan_outstanding_usd -= principal_paid_usd
        loan.last_repayment_date = _fmt_d(pdate)
        if loan.unpaid_principal_usd > 1e-9:
            if loan.payment_frequency == "MONTHLY":
                loan.next_payment_due = _fmt_d(_add_months(pdate, 1))
            else:
                loan.next_payment_due = _fmt_d(pdate + timedelta(days=14))
        if loan.unpaid_principal_usd <= 1e-9:
            loan.unpaid_principal_usd = 0.0
            loan.status = "REPAID"
        else:
            loan.status = "ACTIVE"
        loan.updated_at = self._now()
        return {
            "loan_id": loan.loan_id, "participant_id": loan.participant_id,
            "unpaid_principal_usd": loan.unpaid_principal_usd, "last_repayment_date": loan.last_repayment_date,
            "status": loan.status, "account_id": acct.account_id, "loan_outstanding_usd": acct.loan_outstanding_usd,
        }

    @tool
    def list_participant_loans(self, participant_id: str, status: Optional[str] = None) -> dict:
        """List a participant's loans.

        Args:
            participant_id: Participant filter.
            status: Loan status filter.

        Returns:
            Paginated loans.
        """
        if status is not None and status not in ("ACTIVE", "DUE", "DEFAULT", "FORECLOSED", "REPAID"):
            return self._error("invalid_status", "Unknown loan status.", "status")
        rows = [l for l in self.config.loans.values()
                if l.participant_id == participant_id and (status is None or l.status == status)]
        rows = sorted(rows, key=lambda l: l.loan_id)
        return {"object": "list", "data": [r.model_dump() for r in rows], "has_more": False, "total_count": len(rows)}

    @tool
    def process_loan_aging(self, as_of_date: Optional[str] = None) -> dict:
        """Advance loan lifecycle states based on missed repayments.

        Args:
            as_of_date: ISO date to evaluate aging against (defaults to today).

        Returns:
            Summary of status transitions applied.
        """
        try:
            as_of = _parse_d(as_of_date or self._today_str())
        except ValueError:
            return self._error("invalid_request", "Invalid as_of_date.", "as_of_date")
        windows = self.config.profile.policy_windows
        due_days = int(windows.get("loan_due_days", 30))
        foreclose_days = int(windows.get("loan_foreclosure_days", 90))
        transitions = []
        for loan in self.config.loans.values():
            if loan.status == "ACTIVE":
                if loan.next_payment_due:
                    due_on = _parse_d(loan.next_payment_due) + timedelta(days=due_days)
                    if as_of > due_on:
                        loan.status = "DUE"
                        loan.updated_at = self._now()
                        transitions.append({"loan_id": loan.loan_id, "from": "ACTIVE", "to": "DUE"})
            elif loan.status == "DUE":
                if loan.next_payment_due:
                    default_on = _parse_d(loan.next_payment_due) + timedelta(days=foreclose_days)
                    if as_of > default_on:
                        loan.default_date = _fmt_d(as_of)
                        loan.status = "DEFAULT"
                        loan.updated_at = self._now()
                        transitions.append({"loan_id": loan.loan_id, "from": "DUE", "to": "DEFAULT"})
            elif loan.status == "DEFAULT":
                if loan.default_date:
                    foreclose_on = _parse_d(loan.default_date) + timedelta(days=foreclose_days)
                    if as_of > foreclose_on:
                        loan.foreclosure_date = _fmt_d(as_of)
                        loan.status = "FORECLOSED"
                        loan.updated_at = self._now()
                        transitions.append({"loan_id": loan.loan_id, "from": "DEFAULT", "to": "FORECLOSED"})
        return {
            "as_of_date": _fmt_d(as_of),
            "due_days": due_days,
            "foreclosure_days": foreclose_days,
            "transitions": transitions,
            "active_count": sum(1 for l in self.config.loans.values() if l.status == "ACTIVE"),
            "due_count": sum(1 for l in self.config.loans.values() if l.status == "DUE"),
            "default_count": sum(1 for l in self.config.loans.values() if l.status == "DEFAULT"),
            "foreclosed_count": sum(1 for l in self.config.loans.values() if l.status == "FORECLOSED"),
        }

    # -- 8. Distributions ---------------------------------------------------

    @tool
    def create_distribution(self, participant_id: str, type: str, source: str, gross_amount_usd: float,
                            rollover_election: str = "NONE", distributable_event_date: str = "") -> dict:
        """Prepare a distribution.

        Args:
            participant_id: Participant.
            type: Distribution type code.
            source: Source code drawn.
            gross_amount_usd: Gross distribution amount.
            rollover_election: NONE, DIRECT, or INDIRECT_60_DAY.
            distributable_event_date: ISO event date.

        Returns:
            The prepared distribution.
        """
        p = self.config.participants.get(participant_id)
        if p is None:
            return self._error("not_found", "Participant not found.", "participant_id")
        if gross_amount_usd <= 0:
            return self._error("invalid_request", "gross_amount_usd must be positive.", "gross_amount_usd")
        if rollover_election not in ("NONE", "DIRECT", "INDIRECT_60_DAY"):
            return self._error("invalid_request", "Invalid rollover_election.", "rollover_election")
        try:
            event_date = _parse_d(distributable_event_date or self._today_str())
        except ValueError:
            return self._error("invalid_request", "Invalid distributable_event_date.", "distributable_event_date")

        # Validate distributable event
        if type == "TERMINATION":
            if not p.termination_date or _parse_d(p.termination_date) > event_date:
                return self._error("not_distributable_event",
                                   "Participant has no distributable event of the requested type.", "type")
        elif type == "IN_SERVICE_AGE_59_5":
            tod = self._today()
            if _age_on(_parse_d(p.date_of_birth), event_date) < 59.5:
                return self._error("not_distributable_event",
                                   "Participant has not reached age 59½.", "type")
        elif type == "RMD":
            if not p.rmd_age_reached:
                return self._error("not_distributable_event",
                                   "Participant has not reached RMD age.", "type")
            if rollover_election != "NONE":
                return self._error("invalid_request", "RMD money is not eligible for rollover.", "rollover_election")
        elif type == "HARDSHIP":
            plan = self._plan(p.plan_id)
            acct = self._account_for(participant_id)
            if not plan.hardship_eligible or not acct.hardship_distributable:
                return self._error("not_distributable_event",
                                   "Hardship distribution not available.", "type")
        elif type == "QDRO":
            if not any(q.participant_id == participant_id for q in self.config.qdros.values()):
                return self._error("not_distributable_event",
                                   "No QDRO document on file.", "type")
        elif type in ("ROLLOVER_DIRECT", "ROLLOVER_INDIRECT"):
            pass  # distributable event validated by context
        elif type in ("DEATH", "DISABILITY"):
            pass
        else:
            return self._error("invalid_request", "Unknown distribution type.", "type")

        plan = self._plan(p.plan_id)
        acct = self._account_for(participant_id)
        sb = acct.sources.get(source)
        if sb is None:
            return self._error("invalid_request", "Source has no balance.", "source")
        vested_in_source = sb.vested_usd
        if gross_amount_usd > vested_in_source + 1e-9:
            return self._error("not_vested_for_distribution",
                               f"Participant is only {vested_in_source} vested in {source}; a distribution "
                               f"request of {gross_amount_usd} exceeds that.", "gross_amount_usd")

        # withholding
        fed_pct = 0.0
        if type in ("ROLLOVER_DIRECT", "TERMINATION") and rollover_election == "INDIRECT_60_DAY":
            fed_pct = 20.0
        elif type in ("ROLLOVER_DIRECT", "TERMINATION", "IN_SERVICE_AGE_59_5") and rollover_election in ("NONE", "INDIRECT_60_DAY"):
            fed_pct = 20.0
        elif rollover_election == "INDIRECT_60_DAY":
            fed_pct = 20.0
        # premature 10%
        tod_age = _age_on(_parse_d(p.date_of_birth), event_date)
        if type not in ("RMD", "QDRO", "DEATH", "DISABILITY") and rollover_election != "DIRECT" and tod_age < 59.5:
            if fed_pct == 0.0:
                fed_pct = 10.0

        fed_with = gross_amount_usd * fed_pct / 100.0
        net = gross_amount_usd - fed_with

        is_rmd = (type == "RMD")
        status = "PREPARED"
        if rollover_election == "INDIRECT_60_DAY":
            status = "PENDING_ROLLOVER"
        now = self._now()
        dist = Distribution(
            distribution_id=_new_id(self.config, "dist"), participant_id=participant_id,
            account_id=acct.account_id, plan_id=p.plan_id, type=type, source=source,
            gross_amount_usd=gross_amount_usd, federal_withholding_pct=fed_pct,
            state_withholding_pct=0.0, net_amount_usd=net, rollover_election=rollover_election,
            distributable_event_date=_fmt_d(event_date), status=status, created_at=now, updated_at=now,
            rollover_complete=(rollover_election in ("NONE", "DIRECT")), taxable_amount_usd=0.0)
        self.config.distributions[dist.distribution_id] = dist
        return dist.model_dump()

    @tool
    def process_distribution(self, distribution_id: str, paid_date: str) -> dict:
        """Cut the payment on a prepared distribution.

        Args:
            distribution_id: Distribution to process.
            paid_date: ISO payment date.

        Returns:
            The paid distribution.
        """
        dist = self.config.distributions.get(distribution_id)
        if dist is None:
            return self._error("not_found", "Distribution not found.", "distribution_id")
        if dist.status not in ("PREPARED", "PENDING_ROLLOVER"):
            return self._error("distribution_not_prepared", "Distribution is already processed or voided.", "distribution_id")
        try:
            pd = _parse_d(paid_date)
        except ValueError:
            return self._error("invalid_request", "Invalid paid_date.", "paid_date")
        today = self._today()
        if pd > today:
            return self._error("invalid_request", "paid_date cannot be in the future.", "paid_date")

        acct = self._account_for(dist.participant_id)
        sb = acct.sources.get(dist.source)
        if sb is not None:
            vested_reduction = min(dist.gross_amount_usd, sb.vested_usd)
            sb.balance_usd -= dist.gross_amount_usd
            sb.vested_usd -= vested_reduction
            acct.total_balance_usd -= dist.gross_amount_usd
            acct.vested_balance_usd -= vested_reduction

        dist.status = "PROCESSED"
        dist.paid_date = _fmt_d(pd)
        if dist.rollover_election == "INDIRECT_60_DAY":
            days = int(self.config.profile.policy_windows.get("rollover_window_days", 60))
            dist.rollover_window_end = _fmt_d(pd + timedelta(days=days))
            dist.status = "PROCESSED"
        dist.updated_at = self._now()
        return dist.model_dump()

    @tool
    def record_rollover_election(self, distribution_id: str, rolled_over_on_date: str, amount_rolled_usd: float) -> dict:
        """Record an indirect rollover election.

        Args:
            distribution_id: Distribution.
            rolled_over_on_date: ISO rollover date.
            amount_rolled_usd: Amount reinvested.

        Returns:
            Rollover completion result.
        """
        dist = self.config.distributions.get(distribution_id)
        if dist is None:
            return self._error("not_found", "Distribution not found.", "distribution_id")
        if dist.rollover_election != "INDIRECT_60_DAY" or dist.status != "PROCESSED":
            return self._error("invalid_request", "Distribution is not a processed indirect rollover.", "distribution_id")
        try:
            rod = _parse_d(rolled_over_on_date)
        except ValueError:
            return self._error("invalid_request", "Invalid rolled_over_on_date.", "rolled_over_on_date")
        if amount_rolled_usd > dist.gross_amount_usd + 1e-9:
            return self._error("invalid_request",
                               "amount_rolled_usd cannot exceed the distributed gross amount.", "amount_rolled_usd")
        window_end = _parse_d(dist.rollover_window_end)
        # For FIRST-year RMD, window may be null if not indirect
        if rod <= window_end and amount_rolled_usd >= dist.gross_amount_usd - 1e-9:
            dist.rollover_complete = True
            dist.taxable_amount_usd = 0.0
            dist.status = "PROCESSED"
            dist.updated_at = self._now()
            return {
                "distribution_id": dist.distribution_id, "participant_id": dist.participant_id,
                "rollover_election": dist.rollover_election, "rolled_over_on_date": _fmt_d(rod),
                "amount_rolled_usd": amount_rolled_usd, "status": dist.status,
                "rollover_complete": True, "taxable_amount_usd": 0,
            }
        else:
            # partial or late
            if amount_rolled_usd < dist.gross_amount_usd and rod <= window_end:
                taxable = dist.gross_amount_usd - amount_rolled_usd
                dist.taxable_amount_usd = taxable
                dist.status = "PROCESSED"
                dist.rollover_complete = True
                return {
                    "distribution_id": dist.distribution_id, "participant_id": dist.participant_id,
                    "rollover_election": dist.rollover_election, "rolled_over_on_date": _fmt_d(rod),
                    "amount_rolled_usd": amount_rolled_usd, "status": dist.status,
                    "rollover_complete": True, "taxable_amount_usd": taxable,
                }
            else:
                dist.status = "TAXABLE_NOT_ROLLED"
                dist.rollover_complete = False
                dist.taxable_amount_usd = dist.gross_amount_usd
                dist.updated_at = self._now()
                return {
                    "distribution_id": dist.distribution_id, "participant_id": dist.participant_id,
                    "rollover_election": dist.rollover_election, "rolled_over_on_date": _fmt_d(rod),
                    "amount_rolled_usd": amount_rolled_usd, "status": dist.status,
                    "rollover_complete": False, "taxable_amount_usd": dist.gross_amount_usd,
                }

    @tool
    def list_distributions(self, participant_id: str, type: Optional[str] = None,
                           status: Optional[str] = None, rollover_complete: Optional[bool] = None) -> dict:
        """List a participant's distributions.

        Args:
            participant_id: Participant filter.
            type: Distribution type filter.
            status: Status filter.
            rollover_complete: Filter on rollover completion.

        Returns:
            Paginated distributions.
        """
        if status is not None and status not in ("PREPARED", "PENDING_ROLLOVER", "PROCESSED",
                                                  "TAXABLE_NOT_ROLLED", "VOIDED"):
            return self._error("invalid_status", "Unknown distribution status.", "status")
        rows = [d for d in self.config.distributions.values()
                if d.participant_id == participant_id
                and (type is None or d.type == type)
                and (status is None or d.status == status)
                and (rollover_complete is None or d.rollover_complete == rollover_complete)]
        rows = sorted(rows, key=lambda d: d.distribution_id)
        return {"object": "list", "data": [r.model_dump() for r in rows], "has_more": False, "total_count": len(rows)}

    # -- 9. RMD -------------------------------------------------------------

    @tool
    def compute_rmd(self, participant_id: str, rmd_year: Optional[int] = None) -> dict:
        """Compute a participant's RMD projection.

        Args:
            participant_id: Participant.
            rmd_year: Calendar year of the requirement.

        Returns:
            RmdProjection.
        """
        p = self.config.participants.get(participant_id)
        if p is None:
            return self._error("not_found", "Participant not found.", "participant_id")
        if not p.rmd_age_reached:
            return self._error("rmd_not_due", "Participant has not reached RMD age.", "participant_id")
        plan = self._plan(p.plan_id)
        if not plan.rmd_eligible_flag:
            return self._error("rmd_not_due", "Plan is not RMD-eligible.", "participant_id")
        if rmd_year is None:
            rmd_year = self._today().year
        if rmd_year < 1900:
            return self._error("invalid_request", "Invalid rmd_year.", "rmd_year")
        dob = _parse_d(p.date_of_birth)
        # attained age at 12/31 of (rmd_year - 1)
        prior_end = date(rmd_year - 1, 12, 31)
        age_at_prior = _age_on(dob, prior_end)
        if age_at_prior < self.config.profile.rmd_age:
            return self._error("rmd_not_due", "Participant has not reached RMD age.", "participant_id")

        acct = self._account_for(participant_id)
        account_balance = acct.total_balance_usd
        # look up factor by attained age in rmd_year
        age_in_rmd_year = _age_on(dob, date(rmd_year, 12, 31))
        factor = None
        for row in self.config.reference_tables["uniform_lifetime_rmd_factors"].data:
            if int(row["age"]) == age_in_rmd_year:
                factor = float(row["factor"])
                break
        if factor is None:
            return self._error("invalid_request", "No RMD factor for age.", "participant_id")
        rmd_amount = account_balance / factor

        reached_year = dob.year + self.config.profile.rmd_age
        required_begin = date(reached_year + 1, 4, 1)
        first_year = (rmd_year == reached_year)
        annual_due = date(rmd_year, 12, 31)
        due = required_begin if first_year else annual_due

        # satisfied?
        satisfied = 0.0
        for d in self.config.distributions.values():
            if d.participant_id != participant_id or d.type != "RMD":
                continue
            if _parse_d(d.distributable_event_date or d.paid_date).year == rmd_year:
                if d.status == "PROCESSED":
                    satisfied += d.gross_amount_usd
        if satisfied >= rmd_amount - 1e-9:
            status = "TAKEN"
        else:
            today = self._today()
            if today > due:
                status = "OVERDUE"
            else:
                status = "DUE"
        return {
            "participant_id": participant_id,
            "plan_id": p.plan_id,
            "rmd_year": rmd_year,
            "account_balance_usd": account_balance,
            "life_expectancy_factor": factor,
            "rmd_amount_usd": round(rmd_amount, 2),
            "first_year_rmd": first_year,
            "required_begin_date": _fmt_d(required_begin),
            "annual_due_date": _fmt_d(annual_due),
            "satisfied_for_year": (status == "TAKEN"),
            "status": status,
        }

    # -- 10. ADP/ACP --------------------------------------------------------

    @tool
    def run_adp_test(self, plan_id: str, plan_year: int) -> dict:
        """Run the ADP/ACP nondiscrimination test.

        Args:
            plan_id: Plan.
            plan_year: Plan year tested.

        Returns:
            TestResult.
        """
        plan = self.config.plans.get(plan_id)
        if plan is None:
            return self._error("invalid_plan", "Unknown plan.", "plan_id")
        if plan_year < int(plan.plan_year_start[:4]) or plan_year > int(plan.plan_year_end[:4]):
            return self._error("invalid_plan_year", "Plan year outside the tested range.", "plan_year")

        # Compute deferrals and match for the year
        hce_defer = 0.0
        nhce_defer = 0.0
        hce_match_a = 0.0
        nhce_match_a = 0.0
        hce_comp_total = 0.0
        nhce_comp_total = 0.0
        for p in self.config.participants.values():
            if p.plan_id != plan_id:
                continue
            comp = 100000.0 if not p.hce else 300000.0
            if p.hce:
                hce_comp_total += comp
            else:
                nhce_comp_total += comp
        for c in self.config.contributions.values():
            b = self.config.batches.get(c.batch_id)
            if b is None or self._deferral_year(b.payroll_date) != plan_year:
                continue
            if c.status == "REJECTED":
                continue
            pp = self.config.participants.get(c.participant_id)
            if pp is None or pp.plan_id != plan_id:
                continue
            comp = 300000.0 if pp.hce else 100000.0
            if c.source in ("PRE_TAX_401K", "ROTH_401K", "CATCH_UP"):
                if pp.hce:
                    hce_defer += c.gross_amount_usd
                else:
                    nhce_defer += c.gross_amount_usd
            elif c.source == "EMPLOYER_MATCH":
                if pp.hce:
                    hce_match_a += c.gross_amount_usd
                else:
                    nhce_match_a += c.gross_amount_usd

        hce_adp = (hce_defer / hce_comp_total * 100.0) if hce_comp_total else 0.0
        nhce_adp = (nhce_defer / nhce_comp_total * 100.0) if nhce_comp_total else 0.0
        hce_acp = (hce_match_a / hce_comp_total * 100.0) if hce_comp_total else 0.0
        nhce_acp = (nhce_match_a / nhce_comp_total * 100.0) if nhce_comp_total else 0.0

        if plan.prior_year_hce_adp is not None:
            adp_limit = plan.prior_year_hce_adp
        else:
            adp_limit = nhce_adp + 2.0
        if plan.prior_year_hce_acp is not None:
            acp_limit = plan.prior_year_hce_acp
        else:
            acp_limit = nhce_acp + 2.0

        adp_result = "PASS" if hce_adp <= adp_limit else "FAIL"
        acp_result = "PASS" if hce_acp <= acp_limit else "FAIL"
        # excess contributions (simple)
        adp_excess = 0.0
        acp_excess = 0.0
        if adp_result == "FAIL":
            # deferrals to reduce hce_adp to limit
            excess_pct = hce_adp - adp_limit
            adp_excess = hce_comp_total * excess_pct / 100.0
        if acp_result == "FAIL":
            excess_pct = hce_acp - acp_limit
            acp_excess = hce_comp_total * excess_pct / 100.0

        existing = next((t for t in self.config.tests.values()
                         if t.plan_id == plan_id and t.plan_year == plan_year), None)
        if existing:
            existing.hce_adp = round(hce_adp, 2)
            existing.nhce_adp = round(nhce_adp, 2)
            existing.hce_acp = round(hce_acp, 2)
            existing.nhce_acp = round(nhce_acp, 2)
            existing.adp_limit = round(adp_limit, 2)
            existing.acp_limit = round(acp_limit, 2)
            existing.adp_result = adp_result
            existing.acp_result = acp_result
            existing.adp_excess_usd = round(adp_excess, 2)
            existing.acp_excess_usd = round(acp_excess, 2)
            existing.status = "CERTIFIED"
            test = existing
        else:
            test = TestResult(
                test_id=_new_id(self.config, "test"), plan_id=plan_id, plan_year=plan_year,
                hce_adp=round(hce_adp, 2), nhce_adp=round(nhce_adp, 2),
                hce_acp=round(hce_acp, 2), nhce_acp=round(nhce_acp, 2),
                adp_limit=round(adp_limit, 2), acp_limit=round(acp_limit, 2),
                adp_result=adp_result, acp_result=acp_result,
                adp_excess_usd=round(adp_excess, 2), acp_excess_usd=round(acp_excess, 2),
                status="CERTIFIED")
            self.config.tests[test.test_id] = test
        return test.model_dump()

    # -- 11. Statements -----------------------------------------------------

    @tool
    def prepare_plan_statement(self, participant_id: str, as_of_date: str, type: str = "QUARTERLY") -> dict:
        """Generate a participant statement snapshot.

        Args:
            participant_id: Participant.
            as_of_date: ISO period-end snapshot date.
            type: QUARTERLY or ANNUAL.

        Returns:
            The Statement.
        """
        if type not in ("QUARTERLY", "ANNUAL"):
            return self._error("invalid_statement_type", "Statement type must be QUARTERLY or ANNUAL.", "type")
        p = self.config.participants.get(participant_id)
        if p is None:
            return self._error("not_found", "Participant not found.", "participant_id")
        try:
            _parse_d(as_of_date)
        except ValueError:
            return self._error("invalid_request", "Invalid as_of_date.", "as_of_date")
        acct = self._account_for(participant_id)
        as_of = _parse_d(as_of_date)
        year = as_of.year
        plan = self._plan(p.plan_id)

        def _vested_add(c: Contribution) -> float:
            # Elective sources credit 100% vested; employer match vests by schedule.
            if c.source == "EMPLOYER_MATCH":
                return c.gross_amount_usd * self._vested_pct(plan, p.years_of_vesting_service) / 100.0
            return c.gross_amount_usd

        # Accepted contributions ever recorded for this participant/account.
        accepted = [
            c for c in self.config.contributions.values()
            if c.participant_id == participant_id and c.status != "REJECTED"
            and c.account_id == acct.account_id
            and c.batch_id in self.config.batches
        ]
        # Opening balances = live balances minus every accepted contribution.
        opening_bal = {src: sb.balance_usd for src, sb in acct.sources.items()}
        opening_vest = {src: sb.vested_usd for src, sb in acct.sources.items()}
        for c in accepted:
            opening_bal[c.source] = opening_bal.get(c.source, 0.0) - c.gross_amount_usd
            opening_vest[c.source] = opening_vest.get(c.source, 0.0) - _vested_add(c)

        # As-of snapshot: opening balances plus contributions paid on or before as_of_date.
        asof_contribs = [
            c for c in accepted
            if _parse_d(self.config.batches[c.batch_id].payroll_date) <= as_of
        ]
        stmt_sources = {}
        stmt_total = 0.0
        stmt_vested = 0.0
        for src in opening_bal:
            add_bal = sum(c.gross_amount_usd for c in asof_contribs if c.source == src)
            add_vest = sum(_vested_add(c) for c in asof_contribs if c.source == src)
            sb_bal = max(0.0, opening_bal[src] + add_bal)
            sb_vest = max(0.0, opening_vest.get(src, 0.0) + add_vest)
            stmt_sources[src] = {"balance_usd": round(sb_bal, 2), "vested_usd": round(sb_vest, 2)}
            stmt_total += sb_bal
            stmt_vested += sb_vest

        contrib_ytd = sum(
            c.gross_amount_usd for c in asof_contribs
            if self._deferral_year(self.config.batches[c.batch_id].payroll_date) == year)
        earnings = max(0.0, stmt_total - contrib_ytd)
        required = as_of + timedelta(days=45)
        stmt = Statement(
            statement_id=_new_id(self.config, "stmt"), plan_id=p.plan_id,
            participant_id=participant_id, account_id=acct.account_id, as_of_date=_fmt_d(as_of),
            type=type,
            sources=stmt_sources,
            total_balance_usd=round(stmt_total, 2), vested_balance_usd=round(stmt_vested, 2),
            contributions_ytd_usd=round(contrib_ytd, 2), earnings_ytd_usd=round(earnings, 2),
            issued_date=self._today_str(), required_by=_fmt_d(required))
        self.config.statements[stmt.statement_id] = stmt
        return stmt.model_dump()

    # -- 12. Deadlines ------------------------------------------------------

    @tool
    def list_deadlines(self, kind: Optional[str] = None, plan_id: Optional[str] = None,
                       participant_id: Optional[str] = None, due_from: Optional[str] = None,
                       due_to: Optional[str] = None, status: Optional[str] = None,
                       horizon_days: Optional[int] = None, include_overdue: bool = True,
                       limit: int = 50) -> dict:
        """Derive the dated-obligation inventory.

        Args:
            kind: Deadline kind filter.
            plan_id: Plan filter.
            participant_id: Participant filter.
            due_from: Lower due-date bound.
            due_to: Upper due-date bound.
            status: OPEN, DUE, OVERDUE, SATISFIED filter.
            horizon_days: Only deadlines within this many days.
            include_overdue: Include overdue even outside horizon.
            limit: Page size.

        Returns:
            Paginated deadlines.
        """
        valid_kinds = ["CONTRIBUTION_REMITTANCE", "FORM_5500", "RMD", "ROLLOVER_60_DAY", "LOAN_REPAYMENT",
                       "LOAN_DEFAULT", "STATEMENT", "ADP_TEST", "CONTRIBUTION_LIMIT"]
        if kind is not None and kind not in valid_kinds:
            return self._error("invalid_kind", "Unknown deadline kind.", "kind")
        if status is not None and status not in ("OPEN", "DUE", "OVERDUE", "SATISFIED"):
            return self._error("invalid_request", "Unknown deadline status.", "status")

        today = self._today()
        rows = []

        # CONTRIBUTION_REMITTANCE
        for batch in self.config.batches.values():
            if plan_id is not None and batch.plan_id != plan_id:
                continue
            due = _parse_d(batch.remittance_deadline)
            dl_status = "SATISFIED" if batch.status == "REMITTED" else ("OVERDUE" if today > due else "OPEN")
            rows.append({
                "deadline_id": f"dl_remit_{batch.batch_id}_{batch.remittance_deadline}", "kind": "CONTRIBUTION_REMITTANCE",
                "subject_type": "ContributionBatch", "subject_id": batch.batch_id,
                "basis_date": batch.payroll_date, "due_date": _fmt_d(due),
                "days_remaining": (due - today).days, "status": dl_status,
                "statutory_basis": "29 CFR 2510.3-102"})

        # FORM_5500
        for p in self.config.plans.values():
            if plan_id is not None and p.plan_id != plan_id:
                continue
            next_year = p.last_form_5500_filed_year + 1
            if next_year <= self._today().year:
                due = date(next_year, 7, 31)
                dl_status = "OVERDUE" if today > due else "OPEN"
                rows.append({
                    "deadline_id": f"dl_5500_{p.plan_id}_{next_year}", "kind": "FORM_5500",
                    "subject_type": "Plan", "subject_id": p.plan_id, "basis_date": _fmt_d(date(next_year, 1, 1)),
                    "due_date": _fmt_d(due), "days_remaining": (due - today).days, "status": dl_status,
                    "statutory_basis": "IRC 6058 / DOL 2520.104a"})

        # RMD
        for pid, part in self.config.participants.items():
            if participant_id is not None and pid != participant_id:
                continue
            if plan_id is not None and part.plan_id != plan_id:
                continue
            if part.rmd_age_reached:
                proj = self.compute_rmd(pid)
                if isinstance(proj, dict) and "error" in proj:
                    continue
                due = _parse_d(proj["annual_due_date"]) if not proj["first_year_rmd"] else _parse_d(proj["required_begin_date"])
                dl_status = proj["status"]
                rows.append({
                    "deadline_id": f"dl_rmd_{pid}_{proj['rmd_year']}", "kind": "RMD",
                    "subject_type": "Participant", "subject_id": pid, "basis_date": _fmt_d(due),
                    "due_date": proj["annual_due_date"], "days_remaining": (due - today).days,
                    "status": dl_status, "statutory_basis": "IRC 401(a)(9)"})

        # ROLLOVER_60_DAY
        for d in self.config.distributions.values():
            if participant_id is not None and d.participant_id != participant_id:
                continue
            if plan_id is not None and d.plan_id != plan_id:
                continue
            if d.rollover_election == "INDIRECT_60_DAY" and d.rollover_window_end and d.status != "TAXABLE_NOT_ROLLED":
                due = _parse_d(d.rollover_window_end)
                dl_status = "SATISFIED" if d.rollover_complete else ("OVERDUE" if today > due else "OPEN")
                rows.append({
                    "deadline_id": f"dl_roll_{d.distribution_id}_{d.rollover_window_end}", "kind": "ROLLOVER_60_DAY",
                    "subject_type": "Distribution", "subject_id": d.distribution_id,
                    "basis_date": d.paid_date or "", "due_date": _fmt_d(due), "days_remaining": (due - today).days,
                    "status": dl_status, "statutory_basis": "IRC 402(c)(3)"})

        # LOAN_REPAYMENT / DEFAULT
        for l in self.config.loans.values():
            if participant_id is not None and l.participant_id != participant_id:
                continue
            if plan_id is not None and l.plan_id != plan_id:
                continue
            if l.status in ("ACTIVE", "DUE"):
                due = l.next_payment_due
                if due:
                    ddue = _parse_d(due)
                    dl_status = "OVERDUE" if today > ddue else "OPEN"
                    rows.append({
                        "deadline_id": f"dl_loanrepay_{l.loan_id}_{due}", "kind": "LOAN_REPAYMENT",
                        "subject_type": "Loan", "subject_id": l.loan_id, "basis_date": l.last_repayment_date or "",
                        "due_date": due, "days_remaining": (ddue - today).days, "status": dl_status,
                        "statutory_basis": "IRC 72(p)(2)(C)"})
            if l.status == "DEFAULT":
                due = _parse_d(l.default_date) if l.default_date else today
                dl_status = "OVERDUE" if today > due else "OPEN"
                rows.append({
                    "deadline_id": f"dl_loandefault_{l.loan_id}_{due}", "kind": "LOAN_DEFAULT",
                    "subject_type": "Loan", "subject_id": l.loan_id, "basis_date": l.default_date or "",
                    "due_date": _fmt_d(due), "days_remaining": (due - today).days, "status": dl_status,
                    "statutory_basis": "IRC 72(p)"})

        # STATEMENT
        for s in self.config.statements.values():
            if participant_id is not None and s.participant_id != participant_id:
                continue
            if plan_id is not None and s.plan_id != plan_id:
                continue
            due = _parse_d(s.required_by)
            dl_status = "SATISFIED" if _parse_d(s.issued_date) <= due else ("OVERDUE" if today > due else "OPEN")
            rows.append({
                "deadline_id": f"dl_stmt_{s.statement_id}_{s.required_by}", "kind": "STATEMENT",
                "subject_type": "Statement", "subject_id": s.statement_id, "basis_date": s.as_of_date,
                "due_date": _fmt_d(due), "days_remaining": (due - today).days, "status": dl_status,
                "statutory_basis": "DOL 2520.104b-10"})

        # ADP_TEST
        for t in self.config.tests.values():
            if plan_id is not None and t.plan_id != plan_id:
                continue
            due = date(t.plan_year, 12, 31) + timedelta(days=0)
            dl_status = "SATISFIED" if t.status == "CERTIFIED" else "OVERDUE"
            rows.append({
                "deadline_id": f"dl_adp_{t.test_id}_{t.plan_year}", "kind": "ADP_TEST",
                "subject_type": "TestResult", "subject_id": t.test_id, "basis_date": _fmt_d(date(t.plan_year, 1, 1)),
                "due_date": _fmt_d(due), "days_remaining": (due - today).days, "status": dl_status,
                "statutory_basis": "IRC 401(k)(3)"})

        # CONTRIBUTION_LIMIT
        limit_row = self._limit()
        row_by_participant = {}
        for c in self.config.contributions.values():
            pidc = c.participant_id
            if participant_id is not None and pidc != participant_id:
                continue
            if c.status == "REJECTED":
                continue
            row_by_participant[pidc] = c
        for pidc in row_by_participant:
            if plan_id is not None:
                pass
            due = date(self._today().year, 12, 31)
            dl_status = "OPEN"
            rows.append({
                "deadline_id": f"dl_limit_{pidc}_{self._today_str()}", "kind": "CONTRIBUTION_LIMIT",
                "subject_type": "Participant", "subject_id": pidc, "basis_date": self._today_str(),
                "due_date": _fmt_d(due), "days_remaining": (due - today).days, "status": dl_status,
                "statutory_basis": "IRC 402(g)/415(c)"})

        # filters
        if kind is not None:
            rows = [r for r in rows if r["kind"] == kind]
        due_from_d = None
        if due_from:
            try:
                due_from_d = _parse_d(due_from)
            except ValueError:
                return self._error("invalid_request", "Invalid due_from date.", "due_from")
            rows = [r for r in rows if _parse_d(r["due_date"]) >= due_from_d]
        due_to_d = None
        if due_to:
            try:
                due_to_d = _parse_d(due_to)
            except ValueError:
                return self._error("invalid_request", "Invalid due_to date.", "due_to")
            rows = [r for r in rows if _parse_d(r["due_date"]) <= due_to_d]
        if status is not None:
            rows = [r for r in rows if r["status"] == status]
        if horizon_days is not None:
            filtered = []
            for r in rows:
                within = abs(r["days_remaining"]) <= horizon_days
                if within:
                    filtered.append(r)
                elif r["status"] == "OVERDUE" and include_overdue:
                    filtered.append(r)
            rows = filtered

        rows = sorted(rows, key=lambda r: r["due_date"])
        page = rows[:limit]
        return {"object": "list", "data": page, "has_more": len(rows) > limit, "total_count": len(rows)}

    # -- 13. Compliance -----------------------------------------------------

    @tool
    def check_plan_compliance(self, plan_id: Optional[str] = None, participant_id: Optional[str] = None,
                              as_of_date: Optional[str] = None) -> dict:
        """Sweep every clock for violations and warnings.

        Args:
            plan_id: Plan filter.
            participant_id: Participant filter.
            as_of_date: ISO audit date.

        Returns:
            Violations and warnings.
        """
        if plan_id is not None and self.config.plans.get(plan_id) is None:
            return self._error("invalid_plan", "Unknown plan.", "plan_id")
        try:
            as_of = _parse_d(as_of_date or self._today_str())
        except ValueError:
            return self._error("invalid_request", "Invalid as_of_date.", "as_of_date")
        violations = []
        warnings = []

        planned_ids = set()
        if plan_id:
            planned_ids.add(plan_id)

        batches = [b for b in self.config.batches.values() if not plan_id or b.plan_id == plan_id]
        # contribution remittance
        for b in batches:
            rem = next((r for r in self.config.remittances.values() if r.batch_id == b.batch_id), None)
            if rem and rem.business_days_late > 0:
                violations.append({
                    "code": "batch_late_remittance", "severity": "HIGH",
                    "citation": "29 CFR 2510.3-102 / FAB 2004-02",
                    "subject_type": "ContributionBatch", "subject_id": b.batch_id,
                    "message": f"Batch remitted {rem.business_days_late} business days late.",
                    "remedy": "Correct the DOL remittance violation."})
            if not rem and b.status != "REJECTED":
                warnings.append({
                    "code": "pending_remittance", "severity": "LOW",
                    "citation": "29 CFR 2510.3-102", "subject_type": "ContributionBatch",
                    "subject_id": b.batch_id,
                    "message": "Batch has not yet been remitted.",
                    "remedy": "Remit the batch by its deadline."})

        # Form 5500
        for p in self.config.plans.values():
            if plan_id is not None and p.plan_id != plan_id:
                continue
            next_year = p.last_form_5500_filed_year + 1
            if next_year <= as_of.year:
                due = date(next_year, 7, 31)
                if as_of > due:
                    violations.append({
                        "code": "form_5500_overdue", "severity": "HIGH", "citation": "IRC 6058 / DOL 2520.104a",
                        "subject_type": "Plan", "subject_id": p.plan_id,
                        "message": f"Form 5500 for plan year {next_year} is overdue.",
                        "remedy": "File Form 5500 by the extended deadline."})

        # RMD
        for pid, part in self.config.participants.items():
            if participant_id is not None and pid != participant_id:
                continue
            if plan_id is not None and part.plan_id != plan_id:
                continue
            if part.rmd_age_reached:
                proj = self.compute_rmd(pid)
                if isinstance(proj, dict) and "error" in proj:
                    continue
                if proj["status"] == "OVERDUE":
                    violations.append({
                        "code": "rmd_overdue", "severity": "HIGH", "citation": "IRC 401(a)(9)",
                        "subject_type": "Participant", "subject_id": pid,
                        "message": f"RMD for {proj['rmd_year']} is not yet satisfied.",
                        "remedy": "Process the RMD distribution."})
                elif proj["status"] == "DUE":
                    warnings.append({
                        "code": "rmd_due", "severity": "MEDIUM", "citation": "IRC 401(a)(9)",
                        "subject_type": "Participant", "subject_id": pid,
                        "message": f"RMD for {proj['rmd_year']} is not yet satisfied.",
                        "remedy": "Process the RMD distribution."})

        # Rollovers
        for d in self.config.distributions.values():
            if participant_id is not None and d.participant_id != participant_id:
                continue
            if plan_id is not None and d.plan_id != plan_id:
                continue
            if d.rollover_election == "INDIRECT_60_DAY" and d.rollover_window_end and d.status != "TAXABLE_NOT_ROLLED":
                if not d.rollover_complete and as_of > _parse_d(d.rollover_window_end):
                    violations.append({
                        "code": "rollover_window_expired", "severity": "HIGH", "citation": "IRC 402(c)(3)",
                        "subject_type": "Distribution", "subject_id": d.distribution_id,
                        "message": "Indirect rollover was not completed within the 60-day window.",
                        "remedy": "Treat the distribution as taxable."})

        # Loans - outstanding deemed distributions
        for l in self.config.loans.values():
            if participant_id is not None and l.participant_id != participant_id:
                continue
            if plan_id is not None and l.plan_id != plan_id:
                continue
            if l.status == "DEFAULT":
                violations.append({
                    "code": "deemed_distribution_unprocessed", "severity": "HIGH",
                    "citation": "IRC 72(p)", "subject_type": "Loan", "subject_id": l.loan_id,
                    "message": "Loan is in DEFAULT with an unprocessed deemed distribution.",
                    "remedy": "Process the deemed distribution."})
            elif l.status == "FORECLOSED":
                violations.append({
                    "code": "deemed_distribution_unprocessed", "severity": "HIGH",
                    "citation": "IRC 72(p)", "subject_type": "Loan", "subject_id": l.loan_id,
                    "message": "Loan is FORECLOSED with an unprocessed deemed distribution.",
                    "remedy": "Process the deemed distribution."})

        # ADP/ACP
        for t in self.config.tests.values():
            if plan_id is not None and t.plan_id != plan_id:
                continue
            if t.status != "CERTIFIED":
                warnings.append({
                    "code": "adp_test_not_certified", "severity": "MEDIUM", "citation": "IRC 401(k)(3)",
                    "subject_type": "TestResult", "subject_id": t.test_id,
                    "message": f"ADP/ACP test for {t.plan_year} has not been certified.",
                    "remedy": "Certify the test."})
            if t.adp_result == "FAIL" or t.acp_result == "FAIL":
                violations.append({
                    "code": "adp_acp_test_failed", "severity": "HIGH", "citation": "IRC 401(k)(3)/401(m)(2)",
                    "subject_type": "TestResult", "subject_id": t.test_id,
                    "message": f"ADP/ACP test for {t.plan_year} failed and excess contributions must be corrected.",
                    "remedy": "Correct excess contributions."})

        # statements violation - report per participants actively needing statement
        for s in self.config.statements.values():
            if participant_id is not None and s.participant_id != participant_id:
                continue
            if plan_id is not None and s.plan_id != plan_id:
                continue
            if _parse_d(s.issued_date) > _parse_d(s.required_by):
                violations.append({
                    "code": "statement_overdue", "severity": "MEDIUM", "citation": "DOL 2520.104b-10",
                    "subject_type": "Statement", "subject_id": s.statement_id,
                    "message": "Statement furnished after the 45-day deadline.",
                    "remedy": "Issue the statement promptly."})

        # contribution over-limit (shouldn't exist per G2)
        for c in self.config.contributions.values():
            if c.status == "REJECTED" and c.rejected_reason in ("OVER_402G", "EXCEEDS_415C"):
                continue  # correctly rejected, no violation

        return {
            "plan_id": plan_id or list(self.config.plans.keys())[0],
            "as_of_date": _fmt_d(as_of),
            "violations": violations,
            "warnings": warnings,
        }


def _safe_harbor_match(elec_pct: float, deferral_usd: float, cap_pct: float) -> float:
    """Safe-harbor basic/enhanced match approximated from election percent and deferral dollars."""
    # 100% up to 3%, 50% of 3-5% (basic). Enhanced: 100% up to 4%, 50% of 4-6%.
    if elec_pct <= 0:
        return 0.0
    # Determine percent matched
    if cap_pct <= 3.0:
        # basic
        matched_frac = elec_pct
        if matched_frac > 3.0:
            matched_frac = 3.0 + (elec_pct - 3.0) * 0.5
            if matched_frac > 5.0:
                matched_frac = 5.0
    else:
        matched_frac = elec_pct
        if matched_frac > 4.0:
            matched_frac = 4.0 + (elec_pct - 4.0) * 0.5
            if matched_frac > 6.0:
                matched_frac = 6.0
    # Match rate = matched_frac / elec_pct of deferral
    rate = (matched_frac / elec_pct) if elec_pct else 0.0
    return deferral_usd * rate


TOOL_CLASS = RetirementPlanDesk