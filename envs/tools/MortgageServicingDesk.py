from __future__ import annotations

import re
from datetime import date, datetime, timedelta
from typing import Any, Dict, List, Optional

from pydantic import BaseModel, Field, field_validator

from src.utils.decorator import tool

# ---------------------------------------------------------------------------
# Date helpers
# ---------------------------------------------------------------------------

def _parse(d: str) -> date:
    return datetime.strptime(d, "%Y-%m-%d").date()


def _fmt(d: date) -> str:
    return d.isoformat()


def _add_months(d: date, months: int) -> date:
    """Add a number of months to a date, clamping day to end of month."""
    month_index = d.month - 1 + months
    year = d.year + month_index // 12
    month = month_index % 12 + 1
    day = min(d.day, _days_in_month(year, month))
    return date(year, month, day)


def _days_in_month(year: int, month: int) -> int:
    if month == 12:
        next_month = date(year + 1, 1, 1)
    else:
        next_month = date(year, month + 1, 1)
    return (next_month - date(year, month, 1)).days


def next_business_day(cal: List[str], d: str) -> str:
    """Advance to the next business-day calendar entry on or after d."""
    target = _parse(d)
    for entry in sorted(cal):
        if _parse(entry) >= target:
            return entry
    # Fallback: naive +1 day
    return _fmt(target + timedelta(days=1))


def add_business_days(cal: List[str], d: str, n: int) -> str:
    """Add n business days from a date using the seeded business-day calendar."""
    base = _parse(d)
    # Build a sorted list of dates >= base, then walk.
    cal_dates = sorted(_parse(c) for c in cal)
    # Include all calendar entries from base forward. Then iterate n times over the
    # union of calendar business days.
    start_index = 0
    while start_index < len(cal_dates) and cal_dates[start_index] < base:
        start_index += 1
    # Collect business days on or after base
    business_days = [cd for cd in cal_dates[start_index:] if cd >= base]
    # Ensure we have enough: extend by adding regular weekdays beyond the calendar range
    walk = business_days[:]
    cursor = max(business_days) if business_days else base
    guard = 0
    while len(walk) < n:
        cursor += timedelta(days=1)
        if cursor.weekday() < 5:
            walk.append(cursor)
        guard += 1
        if guard > 4000:
            break
    # The result after n business days (the nth business day on/after base, exclusive of base itself)
    if n <= 0:
        return _fmt(base)
    result = walk[n - 1]
    return _fmt(result)


# ---------------------------------------------------------------------------
# Database schema
# ---------------------------------------------------------------------------

class ServicerProfile(BaseModel):
    servicer_id: str = Field(default="srv-crestline-001", description="Identifier of the servicing entity")
    servicer_name: str = Field(default="Crestline Mortgage Servicing, LLC", description="Legal name")
    nmls_id: str = Field(default="1234567890", description="NMLS identifier")
    investors: List[str] = Field(default=["FNMA", "FHLMC", "PORTFOLIO"], description="Investor owners")
    policy_windows: Dict[str, float] = Field(default={
        "payoff_statement_days": 5,
        "payoff_good_through_days": 30,
        "escrow_statement_days": 30,
        "escrow_cushion_months": 2,
        "force_placed_notice_days": 45,
        "early_intervention_day": 36,
        "early_intervention_deadline_day": 45,
        "loss_mitigation_eval_days": 30,
        "respa_acknowledge_biz_days": 5,
        "respa_response_biz_days": 30,
        "respa_response_ext_biz_days": 45,
        "foreclosure_120_day_gate": 120,
        "late_fee_grace_days": 15,
    }, description="Statutory/desk windows driving all derivations")
    business_day_calendar: List[str] = Field(default=[
        "2026-03-02", "2026-03-03", "2026-03-04", "2026-03-05",
        "2026-03-06", "2026-03-09", "2026-03-10", "2026-03-11",
        "2026-03-12", "2026-03-13", "2026-03-16", "2026-03-17",
        "2026-03-18", "2026-03-19", "2026-03-20", "2026-03-23",
        "2026-03-24", "2026-03-25", "2026-03-26", "2026-03-27",
    ], description="Seeded business-day calendar for RESPA/payoff offsets")


class Borrower(BaseModel):
    name: str = Field(..., description="Borrower full name")
    ssn_masked: str = Field(..., description="Masked SSN")
    phone: str = Field(..., description="Phone")
    email: str = Field(..., description="Email")
    property_address: str = Field(..., description="Property address")


class Loan(BaseModel):
    loan_number: str = Field(..., pattern=r"^\d{10}$", description="10-digit servicing loan number")
    investor_id: str = Field(default="FNMA", description="Investor owner reference")
    investor_type: str = Field(default="conventional", description="Product channel")
    lien_type: str = Field(default="first", description="Lien position")
    amortization_type: str = Field(default="fixed", description="Amortization type")
    note_rate_pct: float = Field(..., gt=0, description="Contract rate percentage")
    original_principal: float = Field(..., gt=0, description="Original principal")
    current_principal: float = Field(..., ge=0, description="Remaining principal")
    original_term_months: int = Field(..., ge=120, le=480, description="Term in months")
    remaining_term_months: int = Field(..., ge=0, description="Remaining term")
    origination_date: str = Field(..., description="Origination date")
    first_payment_date: str = Field(..., description="First payment date")
    maturity_date: str = Field(..., description="Maturity date")
    scheduled_pi: float = Field(..., gt=0, description="Monthly P+I")
    escrow_account_id: str = Field(default="", description="Link to escrow account")
    borrower: Borrower = Field(..., description="Borrower details")
    loan_status: str = Field(default="current", description="Servicing status")
    delinquency_days: int = Field(default=0, ge=0, description="Days past due")
    next_due_date: str = Field(..., description="Next payment due date")
    last_payment_date: Optional[str] = Field(default=None, description="Last applied payment date")
    last_payment_amount: float = Field(default=0.0, ge=0, description="Last applied payment amount")
    pmi_active: bool = Field(default=False, description="PMI in force")
    pmi_cancel_requested: bool = Field(default=False, description="PMI cancellation requested")
    hazard_insurance_current: bool = Field(default=False, description="Hazard coverage in good standing")
    hazard_policy_id: Optional[str] = Field(default=None, description="Current borrower hazard policy")
    force_placed_open: bool = Field(default=False, description="Active force-placed policy exists")
    late_fee_amount: float = Field(default=0.0, ge=0, description="Scheduled late fee")
    unapplied_funds: float = Field(default=0.0, ge=0, description="Unapplied funds")
    status: str = Field(default="active", description="active/paid_off/service_release")

    @field_validator("investor_type", "lien_type", "amortization_type", "loan_status", "status")
    @classmethod
    def _validate_enums(cls, v: str) -> str:
        investor_types = {"conventional", "fha", "va", "usda", "portfolio"}
        lien_types = {"first", "second"}
        amort_types = {"fixed", "adjustable"}
        loan_statuses = {"current", "delinquent_30", "delinquent_60", "delinquent_90",
                         "delinquent_120_plus", "forbearance", "modified", "suspended",
                         "paid_in_full", "in_foreclosure"}
        statuses = {"active", "paid_off", "service_release"}
        if v in investor_types:
            return v
        if v in lien_types:
            return v
        if v in amort_types:
            return v
        if v in loan_statuses:
            return v
        if v in statuses:
            return v
        raise ValueError(f"Invalid enum value: {v}")


class Payment(BaseModel):
    payment_id: str = Field(..., description="Unique payment id")
    loan_number: str = Field(..., description="Owning loan")
    received_date: str = Field(..., description="Date received")
    received_by: str = Field(default="mail", description="mail/ach/wire/lockbox")
    amount_received: float = Field(..., gt=0, description="Total amount received")
    application_date: str = Field(..., description="Date applied")
    applied_amount: float = Field(default=0.0, ge=0, description="Amount applied to account")
    principal: float = Field(default=0.0, ge=0, description="Applied to principal")
    interest: float = Field(default=0.0, ge=0, description="Applied to interest")
    escrow: float = Field(default=0.0, ge=0, description="Applied to escrow")
    fees_applied: float = Field(default=0.0, ge=0, description="Applied to fees")
    late_fee_charged: float = Field(default=0.0, ge=0, description="Late fee charged")
    unapplied_balance: float = Field(default=0.0, ge=0, description="Excess not applied")
    payment_period: str = Field(..., pattern=r"^\d{4}-\d{2}$", description="YYYY-MM period")
    payoff_flag: bool = Field(default=False, description="Whether this is a payoff")
    status: str = Field(default="applied", description="received/applied/returned/unapplied")
    remaining_principal_after: float = Field(default=0.0, ge=0, description="Principal after applying")
    delinquency_status_after: str = Field(default="CURRENT", description="Delinquency after application")

    @field_validator("received_by", "status")
    @classmethod
    def _validate_enum(cls, v: str) -> str:
        methods = {"mail", "ach", "wire", "lockbox"}
        statuses = {"received", "applied", "returned", "unapplied"}
        if v in methods or v in statuses:
            return v
        raise ValueError(f"Invalid enum value: {v}")


class EscrowItem(BaseModel):
    escrow_item_id: str = Field(..., description="Unique escrow item id")
    item_type: str = Field(..., description="property_tax/hazard_insurance/flood_insurance/pmi/hoa/other")
    annual_amount: float = Field(..., ge=0, description="Annual amount due")
    due_date: str = Field(..., description="Date item is due")
    paid_amount: float = Field(default=0.0, ge=0, description="Amount paid to date")
    last_paid_date: Optional[str] = Field(default=None, description="Most recent payment date")
    payee: str = Field(..., description="Payee")
    account_no: str = Field(default="", description="Payer account reference")
    status: str = Field(default="pending", description="pending/disbursed/overdue")

    @field_validator("item_type")
    @classmethod
    def _validate_type(cls, v: str) -> str:
        types = {"property_tax", "hazard_insurance", "flood_insurance", "pmi", "hoa", "other"}
        if v not in types:
            raise ValueError(f"Invalid escrow item type: {v}")
        return v

    @field_validator("status")
    @classmethod
    def _validate_status(cls, v: str) -> str:
        statuses = {"pending", "disbursed", "overdue"}
        if v not in statuses:
            raise ValueError(f"Invalid escrow item status: {v}")
        return v


class EscrowAccount(BaseModel):
    escrow_account_id: str = Field(..., description="Unique escrow account id")
    loan_number: str = Field(..., description="Owning loan")
    escrow_balance: float = Field(default=0.0, ge=0, description="Current escrow balance")
    computation_year_start: Optional[str] = Field(default=None, description="Start of computation year")
    computation_year_end: Optional[str] = Field(default=None, description="End of computation year")
    next_analysis_date: Optional[str] = Field(default=None, description="When next annual analysis is due")
    cushion: float = Field(default=0.0, ge=0, description="Current cushion")
    target_cushion: float = Field(default=0.0, ge=0, description="Cap = 1/6 projected annual")
    monthly_escrow_payment: float = Field(default=0.0, ge=0, description="Current monthly escrow contribution")
    current_shortage: float = Field(default=0.0, ge=0, description="Shortage from latest analysis")
    current_surplus: float = Field(default=0.0, ge=0, description="Surplus from latest analysis")
    last_annual_statement_date: Optional[str] = Field(default=None, description="Last annual statement date")
    escrow_items: List[EscrowItem] = Field(default=[], description="Escrow items for this account")
    latest_analysis_id: Optional[str] = Field(default=None, description="Latest escrow analysis")


class EscrowDisbursement(BaseModel):
    disbursement_id: str = Field(..., description="Unique disbursement id")
    loan_number: str = Field(..., description="Owning loan")
    escrow_item_id: str = Field(..., description="Escrow item being paid")
    item_type: str = Field(..., description="Type of escrow item")
    disbursement_date: str = Field(..., description="Date of disbursement")
    amount: float = Field(..., gt=0, description="Amount disbursed")
    payee: str = Field(..., description="Payee")
    reference_no: str = Field(default="", description="Check/ACH reference")
    status: str = Field(default="prepared", description="prepared/disbursed/failed/re_issued")

    @field_validator("status")
    @classmethod
    def _validate_status(cls, v: str) -> str:
        statuses = {"prepared", "disbursed", "failed", "re_issued"}
        if v not in statuses:
            raise ValueError(f"Invalid disbursement status: {v}")
        return v


class EscrowAnalysis(BaseModel):
    analysis_id: str = Field(..., description="Unique analysis id")
    loan_number: str = Field(..., description="Owning loan")
    computation_year_start: str = Field(..., description="Start of computation year")
    computation_year_end: str = Field(..., description="End of computation year")
    analysis_date: str = Field(..., description="Date analysis was run")
    projected_annual_disbursements: float = Field(..., ge=0, description="Projected total disbursements")
    total_contributions_collected: float = Field(..., ge=0, description="Total escrow contributions collected")
    cushion_cap: float = Field(..., ge=0, description="Cap = 1/6 projected annual")
    projected_balance: float = Field(..., ge=0, description="Projected end-of-year balance")
    surplus: float = Field(default=0.0, ge=0, description="Surplus")
    shortage: float = Field(default=0.0, ge=0, description="Shortage")
    shortage_repayment_months: int = Field(default=12, ge=1, description="Months to repay shortage")
    adjusted_monthly_escrow_payment: float = Field(default=0.0, ge=0, description="New monthly escrow payment")
    prior_monthly_escrow_payment: float = Field(default=0.0, ge=0, description="Previous monthly escrow payment")
    annual_statement_due_date: str = Field(..., description="computation_year_end + 30 days")
    status: str = Field(default="analysis_complete", description="draft/analysis_complete/statement_issued")

    @field_validator("status")
    @classmethod
    def _validate_status(cls, v: str) -> str:
        statuses = {"draft", "analysis_complete", "statement_issued"}
        if v not in statuses:
            raise ValueError(f"Invalid analysis status: {v}")
        return v


class HazardPolicy(BaseModel):
    hazard_policy_id: str = Field(..., description="Unique policy id")
    loan_number: str = Field(..., description="Owning loan")
    carrier: str = Field(..., description="Insurance carrier")
    policy_number: str = Field(..., description="Policy number")
    coverage_amount: float = Field(..., gt=0, description="Coverage amount")
    effective_date: str = Field(..., description="Policy effective date")
    expiration_date: str = Field(..., description="Policy expiration date")
    evidence_received_date: str = Field(..., description="Date evidence received")
    evidence_valid: bool = Field(default=True, description="Whether evidence is valid")
    premium_escrow: bool = Field(default=True, description="Whether premium is escrowed")
    force_placed: bool = Field(default=False, description="Whether policy is force-placed")
    status: str = Field(default="active", description="active/expired/cancelled/terminated")

    @field_validator("status")
    @classmethod
    def _validate_status(cls, v: str) -> str:
        statuses = {"active", "expired", "cancelled", "terminated"}
        if v not in statuses:
            raise ValueError(f"Invalid hazard policy status: {v}")
        return v


class ForcePlacedInsurance(BaseModel):
    fp_id: str = Field(..., description="Unique force-placed id")
    loan_number: str = Field(..., description="Owning loan")
    hazard_policy_id: Optional[str] = Field(default=None, description="Related borrower policy")
    coverage_lapse_date: str = Field(..., description="Date coverage lapsed")
    notice_sent_date: str = Field(..., description="Date §1024.37 notice sent")
    notice_tracking_no: str = Field(default="", description="Tracking number")
    force_place_eligible_date: str = Field(..., description="notice_sent_date + 45 days")
    force_placed_date: Optional[str] = Field(default=None, description="Date policy placed")
    carrier: Optional[str] = Field(default=None, description="Force-placed carrier")
    annual_premium: Optional[float] = Field(default=None, ge=0, description="Annual premium")
    policy_effective_date: Optional[str] = Field(default=None, description="Policy effective date")
    policy_expiration_date: Optional[str] = Field(default=None, description="Policy expiration date")
    borrower_policy_received_date: Optional[str] = Field(default=None, description="Date borrower coverage received")
    termination_date: Optional[str] = Field(default=None, description="Date policy terminated")
    refund_amount: Optional[float] = Field(default=None, ge=0, description="Force-placed premium refunded")
    status: str = Field(default="notice_sent", description="notice_pending/notice_sent/eligible_to_place/placed/terminated")

    @field_validator("status")
    @classmethod
    def _validate_status(cls, v: str) -> str:
        statuses = {"notice_pending", "notice_sent", "eligible_to_place", "placed", "terminated"}
        if v not in statuses:
            raise ValueError(f"Invalid force-placed status: {v}")
        return v


class RESPARequest(BaseModel):
    respa_request_id: str = Field(..., description="Unique request id")
    loan_number: str = Field(..., description="Owning loan")
    type: str = Field(..., description="error/request_for_information")
    error_category: str = Field(default="other", description="Error category")
    borrower_name: str = Field(default="", description="Borrower name")
    content: str = Field(..., description="Borrower written content")
    received_date: str = Field(..., description="Date received")
    channel: str = Field(default="mail", description="mail/fax/portal")
    acknowledge_due_date: str = Field(..., description="received + 5 business days")
    acknowledge_date: Optional[str] = Field(default=None, description="Date acknowledged")
    response_due_date: str = Field(..., description="received + 30 business days")
    extension_applied: bool = Field(default=False, description="Whether 45-day extension applied")
    extension_reason: Optional[str] = Field(default=None, description="Reason for extension")
    response_due_date_ext: Optional[str] = Field(default=None, description="received + 45 business days if extended")
    resolution: Optional[str] = Field(default=None, description="Written resolution")
    resolution_date: Optional[str] = Field(default=None, description="Date resolved")
    status: str = Field(default="open", description="open/acknowledged/corrected/responded/closed")

    @field_validator("type")
    @classmethod
    def _validate_type(cls, v: str) -> str:
        types = {"error", "request_for_information"}
        if v not in types:
            raise ValueError(f"Invalid RESPA type: {v}")
        return v

    @field_validator("error_category")
    @classmethod
    def _validate_category(cls, v: str) -> str:
        cats = {"escrow_analysis", "payment_application", "payoff_statement",
                "force_placed_insurance", "servicing_transfer", "other"}
        if v not in cats:
            raise ValueError(f"Invalid RESPA error category: {v}")
        return v

    @field_validator("channel", "status")
    @classmethod
    def _validate_channel_status(cls, v: str) -> str:
        channels = {"mail", "fax", "portal"}
        statuses = {"open", "acknowledged", "corrected", "responded", "closed"}
        if v in channels or v in statuses:
            return v
        raise ValueError(f"Invalid value: {v}")


class EarlyIntervention(BaseModel):
    ei_notice_id: str = Field(..., description="Unique early-intervention notice id")
    loan_number: str = Field(..., description="Owning loan")
    first_delinquency_date: str = Field(..., description="First date loan was delinquent")
    delinquency_days: int = Field(..., ge=0, description="Days past due at notice time")
    method: str = Field(default="written", description="written/live_contact")
    notice_date: str = Field(..., description="Date notice provided")
    notice_due_date: str = Field(..., description="36th day of delinquency")
    accomplished_by_date: str = Field(..., description="45th day of delinquency")
    housing_counselor_referral: bool = Field(default=True, description="Counselor referral included")
    status: str = Field(default="issued", description="due/issued/complied/not_complied")

    @field_validator("method", "status")
    @classmethod
    def _validate_enum(cls, v: str) -> str:
        methods = {"written", "live_contact"}
        statuses = {"due", "issued", "complied", "not_complied"}
        if v in methods or v in statuses:
            return v
        raise ValueError(f"Invalid value: {v}")


class LossMitigationApplication(BaseModel):
    application_id: str = Field(..., description="Unique application id")
    loan_number: str = Field(..., description="Owning loan")
    received_date: str = Field(..., description="Date received")
    status: str = Field(default="incomplete", description="Application status")
    completeness_date: Optional[str] = Field(default=None, description="Date became complete")
    evaluation_due_date: Optional[str] = Field(default=None, description="completeness + 30 days")
    evaluation_date: Optional[str] = Field(default=None, description="Date evaluated")
    evaluation_result: Optional[str] = Field(default=None, description="approved/denied/offer_made")
    hardship: str = Field(..., description="Borrower hardship")
    appeal_eligible: bool = Field(default=False, description="Whether borrower may appeal")

    @field_validator("status")
    @classmethod
    def _validate_status(cls, v: str) -> str:
        statuses = {"incomplete", "complete_pending_docs", "complete", "under_review",
                    "evaluated", "withdrawn"}
        if v not in statuses:
            raise ValueError(f"Invalid application status: {v}")
        return v

    @field_validator("evaluation_result")
    @classmethod
    def _validate_result(cls, v: Optional[str]) -> Optional[str]:
        if v is None:
            return v
        results = {"approved", "denied", "offer_made"}
        if v not in results:
            raise ValueError(f"Invalid evaluation result: {v}")
        return v


class LossMitigationAgreement(BaseModel):
    agreement_id: str = Field(..., description="Unique agreement id")
    loan_number: str = Field(..., description="Owning loan")
    application_id: str = Field(..., description="Originating application")
    type: str = Field(..., description="Agreement type")
    terms: Dict[str, float] = Field(default={}, description="Agreement terms")
    start_date: str = Field(..., description="Agreement start date")
    end_date: str = Field(..., description="Agreement end date")
    status: str = Field(default="accepted", description="offered/accepted/active/completed/breached/terminated")
    next_payment_date: str = Field(..., description="Next payment under the agreement")

    @field_validator("type")
    @classmethod
    def _validate_type(cls, v: str) -> str:
        types = {"forbearance", "loan_modification", "repayment_plan", "short_sale", "deed_in_lieu"}
        if v not in types:
            raise ValueError(f"Invalid agreement type: {v}")
        return v

    @field_validator("status")
    @classmethod
    def _validate_status(cls, v: str) -> str:
        statuses = {"offered", "accepted", "active", "completed", "breached", "terminated"}
        if v not in statuses:
            raise ValueError(f"Invalid agreement status: {v}")
        return v


class Payoff(BaseModel):
    payoff_request_id: str = Field(..., description="Unique payoff request id")
    loan_number: str = Field(..., description="Owning loan")
    request_date: str = Field(..., description="Date requested")
    requested_by: str = Field(default="Borrower", description="Who requested payoff")
    statement_due_date: str = Field(..., description="request + 5 business days")
    statement_issue_date: Optional[str] = Field(default=None, description="Date statement issued")
    good_through_date: Optional[str] = Field(default=None, description="statement + 30 days")
    payoff_amount: Optional[float] = Field(default=None, ge=0, description="Itemized total payoff amount")
    principal_due: Optional[float] = Field(default=None, ge=0, description="Current principal")
    accrued_interest: Optional[float] = Field(default=None, ge=0, description="Accrued interest")
    per_diem_interest: Optional[float] = Field(default=None, ge=0, description="Daily interest")
    escrow_balance: Optional[float] = Field(default=None, ge=0, description="Escrow balance")
    fees_due: Optional[float] = Field(default=None, ge=0, description="Fees due")
    unpaid_late_fees: Optional[float] = Field(default=None, ge=0, description="Unpaid late fees")
    status: str = Field(default="requested", description="requested/statement_issued/paid_off/expired")

    @field_validator("status")
    @classmethod
    def _validate_status(cls, v: str) -> str:
        statuses = {"requested", "statement_issued", "paid_off", "expired"}
        if v not in statuses:
            raise ValueError(f"Invalid payoff status: {v}")
        return v


class Deadline(BaseModel):
    deadline_id: str = Field(..., description="Derived unique deadline id")
    loan_number: str = Field(..., description="Owning loan")
    category: str = Field(..., description="Deadline category")
    obligation: str = Field(..., description="Obligation description")
    regulation: str = Field(..., description="Regulation citation")
    basis_date: str = Field(..., description="Basis date")
    due_date: str = Field(..., description="Computed due date")
    days_remaining: int = Field(..., description="Days from today to due date")
    status: str = Field(..., description="open/at_risk/overdue/satisfied")


class ReferenceTable(BaseModel):
    table: str = Field(..., description="Table name")
    rows: List[Dict[str, Any]] = Field(..., description="Lookup rows")


class MainModel(BaseModel):
    current_time: str = Field(default="2026-03-05T00:00:00Z", description="Current time ISO-8601")
    profile: ServicerProfile = Field(default=ServicerProfile(), description="Servicer profile")
    loans: Dict[str, Loan] = Field(default={}, description="Loans keyed by loan_number")
    payments: Dict[str, Payment] = Field(default={}, description="Payments keyed by payment_id")
    escrow_accounts: Dict[str, EscrowAccount] = Field(default={}, description="Escrow accounts keyed by id")
    escrow_disbursements: Dict[str, EscrowDisbursement] = Field(default={}, description="Disbursements keyed by id")
    escrow_analyses: Dict[str, EscrowAnalysis] = Field(default={}, description="Analyses keyed by id")
    hazard_policies: Dict[str, HazardPolicy] = Field(default={}, description="Hazard policies keyed by id")
    force_placed: Dict[str, ForcePlacedInsurance] = Field(default={}, description="Force-placed policies keyed by id")
    respa_requests: Dict[str, RESPARequest] = Field(default={}, description="RESPA requests keyed by id")
    early_interventions: Dict[str, EarlyIntervention] = Field(default={}, description="Early-intervention notices")
    loss_mitigation_applications: Dict[str, LossMitigationApplication] = Field(default={}, description="LM applications")
    loss_mitigation_agreements: Dict[str, LossMitigationAgreement] = Field(default={}, description="LM agreements")
    payoffs: Dict[str, Payoff] = Field(default={}, description="Payoffs keyed by id")
    # ID counters
    payment_seq: int = Field(default=0, description="Payment id counter")
    disbursement_seq: int = Field(default=0, description="Disbursement id counter")
    analysis_seq: int = Field(default=0, description="Analysis id counter")
    respa_seq: int = Field(default=0, description="RESPA request id counter")
    fp_seq: int = Field(default=0, description="Force-placed id counter")
    policy_seq: int = Field(default=0, description="Hazard policy id counter")
    ei_seq: int = Field(default=0, description="Early-intervention id counter")
    lm_seq: int = Field(default=0, description="LM application id counter")
    ag_seq: int = Field(default=0, description="LM agreement id counter")
    payoff_seq: int = Field(default=0, description="Payoff id counter")


DATABASE_SCHEMA = [
    ServicerProfile, Borrower, Loan, Payment, EscrowItem, EscrowAccount,
    EscrowDisbursement, EscrowAnalysis, HazardPolicy, ForcePlacedInsurance,
    RESPARequest, EarlyIntervention, LossMitigationApplication,
    LossMitigationAgreement, Payoff, Deadline, ReferenceTable, MainModel,
]

# Authoring policy
AUTHORING_POLICY = {
    "seed": [
        "/loans", "/payments", "/escrow_accounts", "/escrow_disbursements",
        "/escrow_analyses", "/hazard_policies", "/force_placed",
        "/respa_requests", "/early_interventions", "/loss_mitigation_applications",
        "/loss_mitigation_agreements", "/payoffs", "/profile",
    ],
    "advance": [],
    "protected": [
        "/loans/*/loan_number",
        "/payments/*/payment_id",
        "/escrow_accounts/*/escrow_account_id",
        "/escrow_disbursements/*/disbursement_id",
        "/hazard_policies/*/hazard_policy_id",
        "/force_placed/*/fp_id",
        "/respa_requests/*/respa_request_id",
        "/early_interventions/*/ei_notice_id",
        "/loss_mitigation_applications/*/application_id",
        "/loss_mitigation_agreements/*/agreement_id",
        "/payoffs/*/payoff_request_id",
    ],
    "collections": {
        "/loans": {"key": "loan_number"},
        "/payments": {"key": "payment_id"},
        "/escrow_accounts": {"key": "escrow_account_id"},
        "/escrow_disbursements": {"key": "disbursement_id"},
        "/escrow_analyses": {"key": "analysis_id"},
        "/hazard_policies": {"key": "hazard_policy_id"},
        "/force_placed": {"key": "fp_id"},
        "/respa_requests": {"key": "respa_request_id"},
        "/early_interventions": {"key": "ei_notice_id"},
        "/loss_mitigation_applications": {"key": "application_id"},
        "/loss_mitigation_agreements": {"key": "agreement_id"},
        "/payoffs": {"key": "payoff_request_id"},
    },
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Validate domain invariants on authored state updates."""
    # Check that required per-loan cross-references are consistent.
    # (Host handles path permissions, protected fields, and counters.)
    loans_b = before.get("loans", {})
    loans_a = after.get("loans", {})
    for ln, loan_a in loans_a.items():
        loan_b = loans_b.get(ln)
        if loan_b is None:
            continue
        # identity fields immutable
        for f in ("loan_number", "investor_id", "origination_date", "first_payment_date"):
            if loan_b.get(f) != loan_a.get(f):
                raise ValueError(
                    f"Protected loan field '{f}' on loan {ln} changed from {loan_b.get(f)} to {loan_a.get(f)}"
                )
    # Payments immutable once created
    pay_b = before.get("payments", {})
    pay_a = after.get("payments", {})
    for pid, p_a in pay_a.items():
        p_b = pay_b.get(pid)
        if p_b is not None and p_b != p_a:
            raise ValueError(f"Payment {pid} is immutable but was modified during authoring")


# ---------------------------------------------------------------------------
# Reference data tables
# ---------------------------------------------------------------------------

REFERENCE_TABLES = {
    "deadline_rules": [
        {"key": "payoff_statement_days", "value": 5},
        {"key": "payoff_good_through_days", "value": 30},
        {"key": "escrow_statement_days", "value": 30},
        {"key": "escrow_cushion_months", "value": 2},
        {"key": "force_placed_notice_days", "value": 45},
        {"key": "early_intervention_day", "value": 36},
        {"key": "early_intervention_deadline_day", "value": 45},
        {"key": "loss_mitigation_eval_days", "value": 30},
        {"key": "respa_acknowledge_biz_days", "value": 5},
        {"key": "respa_response_biz_days", "value": 30},
        {"key": "respa_response_ext_biz_days", "value": 45},
        {"key": "foreclosure_120_day_gate", "value": 120},
        {"key": "late_fee_grace_days", "value": 15},
    ],
    "loan_statuses": [
        {"value": "current"}, {"value": "delinquent_30"}, {"value": "delinquent_60"},
        {"value": "delinquent_90"}, {"value": "delinquent_120_plus"},
        {"value": "forbearance"}, {"value": "modified"}, {"value": "suspended"},
        {"value": "paid_in_full"}, {"value": "in_foreclosure"},
    ],
    "investor_types": [
        {"value": "conventional"}, {"value": "fha"}, {"value": "va"},
        {"value": "usda"}, {"value": "portfolio"},
    ],
    "amortization_types": [{"value": "fixed"}, {"value": "adjustable"}],
    "lien_types": [{"value": "first"}, {"value": "second"}],
    "payment_methods": [{"value": "mail"}, {"value": "ach"}, {"value": "wire"}, {"value": "lockbox"}],
    "payment_statuses": [{"value": "received"}, {"value": "applied"}, {"value": "returned"}, {"value": "unapplied"}],
    "escrow_item_types": [
        {"value": "property_tax"}, {"value": "hazard_insurance"}, {"value": "flood_insurance"},
        {"value": "pmi"}, {"value": "hoa"}, {"value": "other"},
    ],
    "escrow_statuses": [{"value": "active"}, {"value": "analysis_due"}, {"value": "statement_issued"}, {"value": "closed"}],
    "disbursement_statuses": [{"value": "prepared"}, {"value": "disbursed"}, {"value": "failed"}, {"value": "re_issued"}],
    "hazard_policy_statuses": [{"value": "active"}, {"value": "expired"}, {"value": "cancelled"}, {"value": "terminated"}],
    "force_placed_statuses": [
        {"value": "notice_pending"}, {"value": "notice_sent"}, {"value": "eligible_to_place"},
        {"value": "placed"}, {"value": "terminated"},
    ],
    "respa_request_types": [{"value": "error"}, {"value": "request_for_information"}],
    "respa_error_categories": [
        {"value": "escrow_analysis"}, {"value": "payment_application"}, {"value": "payoff_statement"},
        {"value": "force_placed_insurance"}, {"value": "servicing_transfer"}, {"value": "other"},
    ],
    "respa_statuses": [{"value": "open"}, {"value": "acknowledged"}, {"value": "corrected"}, {"value": "responded"}, {"value": "closed"}],
    "loss_mitigation_application_statuses": [
        {"value": "incomplete"}, {"value": "complete_pending_docs"}, {"value": "complete"},
        {"value": "under_review"}, {"value": "evaluated"}, {"value": "withdrawn"},
    ],
    "loss_mitigation_agreement_types": [
        {"value": "forbearance"}, {"value": "loan_modification"}, {"value": "repayment_plan"},
        {"value": "short_sale"}, {"value": "deed_in_lieu"},
    ],
    "payoff_statuses": [{"value": "requested"}, {"value": "statement_issued"}, {"value": "paid_off"}, {"value": "expired"}],
    "deadline_categories": [
        {"value": "payment_due"}, {"value": "late_fee"}, {"value": "escrow_statement"},
        {"value": "escrow_disbursement_due"}, {"value": "force_placed_eligible"},
        {"value": "respa_response"}, {"value": "respa_acknowledge"}, {"value": "early_intervention"},
        {"value": "loss_mitigation_eval"}, {"value": "payoff_statement"}, {"value": "foreclosure_gate"},
    ],
}

REFERENCE_VOCABULARY = {}


def _build_vocabulary():
    for table, rows in REFERENCE_TABLES.items():
        for row in rows:
            val = row.get("value")
            if val is not None:
                REFERENCE_VOCABULARY[val] = True
            else:
                REFERENCE_VOCABULARY[row["key"]] = True


_build_vocabulary()


def _advance_time(state: dict, new_time: str) -> dict:
    """Advance the environment clock to a new ISO-8601 timestamp.

    Derived dates (today) are all computed from current_time, so no other
    fields need updating here.

    Args:
        state: Current state dictionary.
        new_time: New ISO-8601 timestamp.

    Returns:
        The updated state dictionary.
    """
    state["current_time"] = new_time
    return state


# ---------------------------------------------------------------------------
# Environment class
# ---------------------------------------------------------------------------

class MortgageServicingDesk:
    def __init__(self, config: dict):
        self.config = MainModel(**config)
        self._wired = False
        self._wire_default_fixtures_if_needed()

    # ------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------
    def _today(self) -> str:
        """Return today's date from the current_time clock."""
        return _fmt(_parse(self.config.current_time[:10]))

    def _now(self) -> date:
        return _parse(self._today())

    def _cal(self) -> List[str]:
        return self.config.profile.business_day_calendar

    def _next_id(self, counter_attr: str, prefix: str, width: int = 8) -> str:
        """Deterministic id allocator skipping existing ids."""
        existing = self._existing_ids()
        while True:
            cur = getattr(self.config, counter_attr)
            setattr(self.config, counter_attr, cur + 1)
            nid = f"{prefix}-{cur + 1:0{width}d}"
            if nid not in existing:
                return nid

    def _existing_ids(self) -> set:
        ids = set()
        ids.update(self.config.payments.keys())
        ids.update(self.config.escrow_disbursements.keys())
        ids.update(self.config.escrow_analyses.keys())
        ids.update(self.config.respa_requests.keys())
        ids.update(self.config.force_placed.keys())
        ids.update(self.config.hazard_policies.keys())
        ids.update(self.config.early_interventions.keys())
        ids.update(self.config.loss_mitigation_applications.keys())
        ids.update(self.config.loss_mitigation_agreements.keys())
        ids.update(self.config.payoffs.keys())
        ids.update(self.config.loans.keys())
        return ids

    def _error(self, etype: str, code: str, message: str, **extra) -> dict:
        body = {"type": etype, "code": code, "message": message}
        body.update(extra)
        return {"error": body}

    def _list_envelope(self, data: List[dict], limit: int, loan_number: Optional[str] = None, total_count: Optional[int] = None) -> dict:
        has_more = len(data) > limit
        data = data[:limit]
        env = {
            "object": "list",
            "has_more": has_more,
            "total_count": total_count if total_count is not None else len(data),
            "data": data,
        }
        if loan_number:
            env["loan_number"] = loan_number
        return env

    # --- delinquency / status derivation ---
    def _derive_loan_status(self, delinquency_days: int) -> str:
        if delinquency_days <= 0:
            return "current"
        if delinquency_days <= 30:
            return "delinquent_30"
        if delinquency_days <= 60:
            return "delinquent_60"
        if delinquency_days <= 90:
            return "delinquent_90"
        return "delinquent_120_plus"

    def _computed_delinquency_days(self, loan: Loan) -> int:
        """Compute delinquency days from next_due_date vs today."""
        today = self._now()
        next_due = _parse(loan.next_due_date)
        if next_due > today:
            return 0
        days = (today - next_due).days + 1
        return max(0, days)

    def _refresh_loan_delinquency(self, loan: Loan) -> None:
        dd = self._computed_delinquency_days(loan)
        loan.delinquency_days = dd
        if loan.loan_status not in ("forbearance", "modified", "suspended", "paid_in_full", "in_foreclosure"):
            loan.loan_status = self._derive_loan_status(dd)

    def _computed_loan_delinquency(self, loan: Loan) -> tuple:
        """Pure version: return (delinquency_days, loan_status) without writing state."""
        dd = self._computed_delinquency_days(loan)
        if loan.loan_status in ("forbearance", "modified", "suspended", "paid_in_full", "in_foreclosure"):
            status = loan.loan_status
        else:
            status = self._derive_loan_status(dd)
        return dd, status

    def _escrow_for_loan(self, loan_number: str) -> Optional[EscrowAccount]:
        loan = self.config.loans.get(loan_number)
        if loan is None or not loan.escrow_account_id:
            return None
        return self.config.escrow_accounts.get(loan.escrow_account_id)

    def _business_day_count(self, start: str, end: str) -> int:
        """Count business days in the calendar between start and end inclusive."""
        s = _parse(start)
        e = _parse(end)
        days = [cd for cd in (sorted(_parse(c) for c in self._cal())) if s <= cd <= e]
        # plus fallback weekdays not in calendar
        cursor = s
        while cursor <= e:
            if cursor.weekday() < 5 and cursor not in days:
                days.append(cursor)
            cursor += timedelta(days=1)
        return len(days)

    def _deadlines_for_loan(self, loan: Loan) -> List[Deadline]:
        """Derive all deadlines for a single loan. Pure function."""
        today = self._now()
        deadlines: List[Deadline] = []
        pw = self.config.profile.policy_windows

        # payment_due
        next_due = _parse(loan.next_due_date)
        days_rem = (next_due - today).days
        status = "overdue" if days_rem < 0 else ("at_risk" if 0 <= days_rem <= 10 else "open")
        deadlines.append(Deadline(
            deadline_id=f"dl-{loan.loan_number}-payment_due",
            loan_number=loan.loan_number,
            category="payment_due",
            obligation="Monthly payment due",
            regulation="Note",
            basis_date=loan.next_due_date,
            due_date=loan.next_due_date,
            days_remaining=days_rem,
            status=status,
        ))

        # late_fee (grace window)
        grace_days = int(pw.get("late_fee_grace_days", 15))
        late_due = _add_months(next_due, -1)
        fee_grace = late_due + timedelta(days=grace_days)
        drem = (fee_grace - today).days
        status = "overdue" if drem < 0 else ("at_risk" if 0 <= drem <= 10 else "open")
        deadlines.append(Deadline(
            deadline_id=f"dl-{loan.loan_number}-late_fee",
            loan_number=loan.loan_number,
            category="late_fee",
            obligation="Late fee may be charged after note grace date",
            regulation="12 CFR §1024.34(a)",
            basis_date=_fmt(late_due),
            due_date=_fmt(fee_grace),
            days_remaining=drem,
            status=status,
        ))

        # escrow statement / analysis
        escrow = self._escrow_for_loan(loan.loan_number)
        if escrow and escrow.computation_year_end:
            cy_end = _parse(escrow.computation_year_end)
            statement_due = cy_end + timedelta(days=int(pw.get("escrow_statement_days", 30)))
            drem = (statement_due - today).days
            status = "overdue" if drem < 0 else ("at_risk" if 0 <= drem <= 10 else "open")
            deadlines.append(Deadline(
                deadline_id=f"dl-{loan.loan_number}-escrow_statement",
                loan_number=loan.loan_number,
                category="escrow_statement",
                obligation="Annual escrow statement and analysis due within 30 days of computation year-end",
                regulation="12 CFR §1024.17",
                basis_date=escrow.computation_year_end,
                due_date=_fmt(statement_due),
                days_remaining=drem,
                status=status,
            ))

        # escrow disbursement due (pending items due)
        if escrow:
            for item in escrow.escrow_items:
                if item.status == "pending":
                    idue = _parse(item.due_date)
                    drem = (idue - today).days
                    status = "overdue" if drem < 0 else ("at_risk" if 0 <= drem <= 10 else "open")
                    deadlines.append(Deadline(
                        deadline_id=f"dl-{loan.loan_number}-escrow_disbursement_due-{item.escrow_item_id}",
                        loan_number=loan.loan_number,
                        category="escrow_disbursement_due",
                        obligation=f"Escrow disbursement due for {item.payee}",
                        regulation="12 CFR §1024.17",
                        basis_date=item.due_date,
                        due_date=item.due_date,
                        days_remaining=drem,
                        status=status,
                    ))

        # force-placed eligible
        for fp in self.config.force_placed.values():
            if fp.loan_number == loan.loan_number and fp.status in ("notice_sent", "eligible_to_place"):
                eligible = _parse(fp.force_place_eligible_date)
                drem = (eligible - today).days
                status = "overdue" if drem < 0 else ("at_risk" if 0 <= drem <= 10 else "open")
                deadlines.append(Deadline(
                    deadline_id=f"dl-{loan.loan_number}-force_placed_eligible",
                    loan_number=loan.loan_number,
                    category="force_placed_eligible",
                    obligation="Force-placed insurance must not be charged before the 45th day after notice",
                    regulation="12 CFR §1024.37",
                    basis_date=fp.notice_sent_date,
                    due_date=fp.force_place_eligible_date,
                    days_remaining=drem,
                    status=status,
                ))

        # respa acknowledge and response
        for rq in self.config.respa_requests.values():
            if rq.loan_number == loan.loan_number and rq.status in ("open", "acknowledged", "corrected"):
                if rq.status in ("open",):
                    ack_due = _parse(rq.acknowledge_due_date)
                    drem = (ack_due - today).days
                    status = "overdue" if drem < 0 else ("at_risk" if 0 <= drem <= 10 else "open")
                    deadlines.append(Deadline(
                        deadline_id=f"dl-{loan.loan_number}-respa_acknowledge-{rq.respa_request_id}",
                        loan_number=loan.loan_number,
                        category="respa_acknowledge",
                        obligation="RESPA acknowledgment due within 5 business days",
                        regulation="12 CFR §1024.35(e)",
                        basis_date=rq.received_date,
                        due_date=rq.acknowledge_due_date,
                        days_remaining=drem,
                        status=status,
                    ))
                resp_due = rq.response_due_date_ext if (rq.extension_applied and rq.response_due_date_ext) else rq.response_due_date
                due = _parse(resp_due)
                drem = (due - today).days
                status = "overdue" if drem < 0 else ("at_risk" if 0 <= drem <= 10 else "open")
                deadlines.append(Deadline(
                    deadline_id=f"dl-{loan.loan_number}-respa_response-{rq.respa_request_id}",
                    loan_number=loan.loan_number,
                    category="respa_response",
                    obligation="RESPA response due within 30 business days of receipt",
                    regulation="12 CFR §1024.35(e)",
                    basis_date=rq.received_date,
                    due_date=resp_due,
                    days_remaining=drem,
                    status=status,
                ))

        # early intervention
        for ei in self.config.early_interventions.values():
            if ei.loan_number == loan.loan_number and ei.status in ("due", "issued"):
                due = _parse(ei.accomplished_by_date)
                drem = (due - today).days
                status = "overdue" if drem < 0 else ("at_risk" if 0 <= drem <= 10 else "open")
                deadlines.append(Deadline(
                    deadline_id=f"dl-{loan.loan_number}-early_intervention-{ei.ei_notice_id}",
                    loan_number=loan.loan_number,
                    category="early_intervention",
                    obligation="Early-intervention notice must be accomplished by the 45th day of delinquency",
                    regulation="12 CFR §1024.39",
                    basis_date=ei.first_delinquency_date,
                    due_date=ei.accomplished_by_date,
                    days_remaining=drem,
                    status=status,
                ))
            elif ei.loan_number == loan.loan_number and ei.status in ("complied", "not_complied"):
                # satisfied
                deadlines.append(Deadline(
                    deadline_id=f"dl-{loan.loan_number}-early_intervention-{ei.ei_notice_id}",
                    loan_number=loan.loan_number,
                    category="early_intervention",
                    obligation="Early-intervention notice accomplished",
                    regulation="12 CFR §1024.39",
                    basis_date=ei.first_delinquency_date,
                    due_date=ei.accomplished_by_date,
                    days_remaining=(_parse(ei.accomplished_by_date) - today).days,
                    status="satisfied",
                ))

        # loss mitigation eval
        for app in self.config.loss_mitigation_applications.values():
            if app.loan_number == loan.loan_number and app.evaluation_due_date and app.status in ("complete", "under_review"):
                due = _parse(app.evaluation_due_date)
                drem = (due - today).days
                status = "overdue" if drem < 0 else ("at_risk" if 0 <= drem <= 10 else "open")
                deadlines.append(Deadline(
                    deadline_id=f"dl-{loan.loan_number}-loss_mitigation_eval-{app.application_id}",
                    loan_number=loan.loan_number,
                    category="loss_mitigation_eval",
                    obligation="Loss-mitigation application must be evaluated within 30 days of completeness",
                    regulation="12 CFR §1024.41",
                    basis_date=app.completeness_date or app.received_date,
                    due_date=app.evaluation_due_date,
                    days_remaining=drem,
                    status=status,
                ))

        # payoff statement
        for po in self.config.payoffs.values():
            if po.loan_number == loan.loan_number and po.status == "requested":
                due = _parse(po.statement_due_date)
                drem = (due - today).days
                status = "overdue" if drem < 0 else ("at_risk" if 0 <= drem <= 10 else "open")
                deadlines.append(Deadline(
                    deadline_id=f"dl-{loan.loan_number}-payoff_statement-{po.payoff_request_id}",
                    loan_number=loan.loan_number,
                    category="payoff_statement",
                    obligation="Payoff statement due within 5 business days of request",
                    regulation="State law / desk policy",
                    basis_date=po.request_date,
                    due_date=po.statement_due_date,
                    days_remaining=drem,
                    status=status,
                ))

        # foreclosure gate
        if loan.delinquency_days > 0:
            gate_days = int(pw.get("foreclosure_120_day_gate", 120))
            gate_date = _parse(loan.next_due_date) + timedelta(days=gate_days)
            drem = (gate_date - today).days
            status = "overdue" if drem < 0 else ("at_risk" if 0 <= drem <= 10 else "open")
            deadlines.append(Deadline(
                deadline_id=f"dl-{loan.loan_number}-foreclosure_gate",
                loan_number=loan.loan_number,
                category="foreclosure_gate",
                obligation="First foreclosure filing not permitted until more than 120 days delinquent",
                regulation="12 CFR §1026.41",
                basis_date=f"delinquent from {loan.next_due_date}",
                due_date=_fmt(gate_date),
                days_remaining=drem,
                status=status,
            ))

        return deadlines

    def _deadline_dicts(self, loan: Loan) -> List[dict]:
        return [d.model_dump() for d in self._deadlines_for_loan(loan)]

    def _wired_fixtures(self) -> None:
        """Ship reference data: the operator's own account and a realistic fixture."""
        today = self._now()

        # --- Loan 1: the healthy conventional loan used in most examples
        loan1 = Loan(
            loan_number="1000234567",
            investor_id="FNMA",
            investor_type="conventional",
            lien_type="first",
            amortization_type="fixed",
            note_rate_pct=4.25,
            original_principal=250000.0,
            current_principal=244812.60,
            original_term_months=360,
            remaining_term_months=352,
            origination_date="2023-05-01",
            first_payment_date="2023-06-01",
            maturity_date="2053-05-01",
            scheduled_pi=1229.85,
            escrow_account_id="esc-0003456",
            borrower=Borrower(
                name="Jordan A. Reyes",
                ssn_masked="***-**-1234",
                phone="555-123-4567",
                email="jreyes@example.com",
                property_address="1420 Maple St, Tampa, FL 33601",
            ),
            loan_status="current",
            delinquency_days=0,
            next_due_date="2026-03-01",
            last_payment_date="2026-02-03",
            last_payment_amount=1892.45,
            pmi_active=True,
            pmi_cancel_requested=False,
            hazard_insurance_current=True,
            hazard_policy_id="hp-0007788",
            force_placed_open=False,
            late_fee_amount=63.25,
            unapplied_funds=0.0,
            status="active",
        )
        self.config.loans[loan1.loan_number] = loan1

        # Escrow account for loan1
        esc1 = EscrowAccount(
            escrow_account_id="esc-0003456",
            loan_number="1000234567",
            escrow_balance=342.33,
            computation_year_start="2025-01-01",
            computation_year_end="2025-12-31",
            next_analysis_date="2026-01-30",
            cushion=342.33,
            target_cushion=298.07,
            monthly_escrow_payment=342.33,
            current_shortage=0.0,
            current_surplus=0.0,
            last_annual_statement_date="2026-01-15",
            escrow_items=[
                EscrowItem(
                    escrow_item_id="ei-ptx-88",
                    item_type="property_tax",
                    annual_amount=1788.40,
                    due_date="2026-01-15",
                    paid_amount=1788.40,
                    last_paid_date="2026-01-15",
                    payee="Hillsborough County Tax Collector",
                    account_no="TX-88712",
                    status="disbursed",
                )
            ],
            latest_analysis_id="anl-000012",
        )
        self.config.escrow_accounts[esc1.escrow_account_id] = esc1

        # Hazard policy for loan1
        hp1 = HazardPolicy(
            hazard_policy_id="hp-0007788",
            loan_number="1000234567",
            carrier="State Farm",
            policy_number="SF-44120",
            coverage_amount=275000.0,
            effective_date="2025-06-01",
            expiration_date="2026-05-31",
            evidence_received_date="2025-06-01",
            evidence_valid=True,
            premium_escrow=True,
            force_placed=False,
            status="active",
        )
        self.config.hazard_policies[hp1.hazard_policy_id] = hp1

        # Payments for loan1 (32 payments)
        for i in range(32):
            pmt_date = _add_months(date(2023, 6, 1), i)
            period = f"{pmt_date.year:04d}-{pmt_date.month:02d}"
            pid = f"pymt-{100000 + i:08d}"
            if i == 31:
                # Feb 2026 payment
                received = "2026-02-03"
                principal = 512.18
                interest = 1037.94
                escrow = 342.33
                applied = 1892.45
                rem = 244812.60
                status = "applied"
            else:
                received = _fmt(pmt_date)
                principal = round(250000.0 / 360, 2)
                interest = round(250000.0 * 0.0425 / 12, 2)
                escrow = 342.33
                applied = round(principal + interest + escrow, 2)
                rem = round(250000.0 - applied * (i + 1), 2)
                status = "applied"
            pmt = Payment(
                payment_id=pid,
                loan_number="1000234567",
                received_date=received,
                received_by="mail",
                amount_received=applied,
                application_date=received,
                applied_amount=applied,
                principal=principal,
                interest=interest,
                escrow=escrow,
                fees_applied=0.0,
                late_fee_charged=0.0,
                unapplied_balance=0.0,
                payment_period=period,
                payoff_flag=False,
                status=status,
                remaining_principal_after=rem,
            )
            self.config.payments[pid] = pmt
        self.config.payment_seq = 100000 + 31

        # Disbursement for loan1 (property tax)
        disp1 = EscrowDisbursement(
            disbursement_id="disp-00021001",
            loan_number="1000234567",
            escrow_item_id="ei-ptx-88",
            item_type="property_tax",
            disbursement_date="2026-01-15",
            amount=1788.40,
            payee="Hillsborough County Tax Collector",
            reference_no="ACH-991204",
            status="disbursed",
        )
        self.config.escrow_disbursements[disp1.disbursement_id] = disp1

        # Mid-cycle prior disbursement within the computation year so run_escrow_analysis
        # is reachable on the seeded loan without advancing the cycle.
        esc1.escrow_items.append(EscrowItem(
            escrow_item_id="ei-hz-23",
            item_type="hazard_insurance",
            annual_amount=720.00,
            due_date="2025-07-01",
            paid_amount=720.00,
            last_paid_date="2025-07-01",
            payee="State Farm",
            account_no="HI-8855",
            status="disbursed",
        ))
        disp_mid = EscrowDisbursement(
            disbursement_id="disp-00021002",
            loan_number="1000234567",
            escrow_item_id="ei-hz-23",
            item_type="hazard_insurance",
            disbursement_date="2025-07-01",
            amount=720.00,
            payee="State Farm",
            reference_no="ACH-991233",
            status="disbursed",
        )
        self.config.escrow_disbursements[disp_mid.disbursement_id] = disp_mid
        self.config.disbursement_seq = 21002

        # Analysis for loan1
        anl1 = EscrowAnalysis(
            analysis_id="anl-000012",
            loan_number="1000234567",
            computation_year_start="2025-01-01",
            computation_year_end="2025-12-31",
            analysis_date="2026-01-15",
            projected_annual_disbursements=4108.00,
            total_contributions_collected=4108.00,
            cushion_cap=684.67,
            projected_balance=342.33,
            surplus=0.0,
            shortage=0.0,
            shortage_repayment_months=12,
            adjusted_monthly_escrow_payment=342.33,
            prior_monthly_escrow_payment=342.33,
            annual_statement_due_date="2026-01-30",
            status="analysis_complete",
        )
        self.config.escrow_analyses[anl1.analysis_id] = anl1
        self.config.analysis_seq = 12

        # --- Loan 2: delinquent fha loan for early-intervention / loss-mitigation workflows
        loan2 = Loan(
            loan_number="1000234599",
            investor_id="FHA",
            investor_type="fha",
            lien_type="first",
            amortization_type="fixed",
            note_rate_pct=3.75,
            original_principal=185000.0,
            current_principal=180250.00,
            original_term_months=360,
            remaining_term_months=281,
            origination_date="2022-02-15",
            first_payment_date="2022-04-01",
            maturity_date="2052-02-15",
            scheduled_pi=856.42,
            escrow_account_id="esc-0009999",
            borrower=Borrower(
                name="Maria Gonzalez",
                ssn_masked="***-**-5678",
                phone="555-987-6543",
                email="mgonzalez@example.com",
                property_address="88 N Harbor Dr, Chicago, IL 60601",
            ),
            loan_status="delinquent_90",
            delinquency_days=64,
            next_due_date="2026-01-01",
            last_payment_date="2025-12-15",
            last_payment_amount=1198.75,
            pmi_active=True,
            pmi_cancel_requested=False,
            hazard_insurance_current=False,
            hazard_policy_id=None,
            force_placed_open=True,
            late_fee_amount=42.50,
            unapplied_funds=0.0,
            status="active",
        )
        self.config.loans[loan2.loan_number] = loan2

        esc2 = EscrowAccount(
            escrow_account_id="esc-0009999",
            loan_number="1000234599",
            escrow_balance=150.00,
            computation_year_start="2025-01-01",
            computation_year_end="2025-12-31",
            next_analysis_date="2026-01-30",
            cushion=150.00,
            target_cushion=125.00,
            monthly_escrow_payment=342.33,
            current_shortage=0.0,
            current_surplus=0.0,
            last_annual_statement_date="2026-01-15",
            escrow_items=[
                EscrowItem(
                    escrow_item_id="ei-ptx-12",
                    item_type="property_tax",
                    annual_amount=1500.00,
                    due_date="2026-03-01",
                    paid_amount=0.0,
                    last_paid_date=None,
                    payee="Cook County Treasurer",
                    account_no="TX-12001",
                    status="pending",
                )
            ],
            latest_analysis_id=None,
        )
        self.config.escrow_accounts[esc2.escrow_account_id] = esc2

        # Force-placed for loan2
        fp1 = ForcePlacedInsurance(
            fp_id="fp-00067",
            loan_number="1000234599",
            hazard_policy_id=None,
            coverage_lapse_date="2026-02-12",
            notice_sent_date="2026-02-12",
            notice_tracking_no="USPS-940011",
            force_place_eligible_date="2026-03-29",
            force_placed_date=None,
            carrier=None,
            annual_premium=None,
            policy_effective_date=None,
            policy_expiration_date=None,
            borrower_policy_received_date=None,
            termination_date=None,
            refund_amount=None,
            status="notice_sent",
        )
        self.config.force_placed[fp1.fp_id] = fp1
        self.config.fp_seq = 67

        # Add an escrow item for loan1 to enable record_escrow_disbursement testing on loan1
        # (hazard insurance item due, not yet disbursed)
        esc1.escrow_items.append(EscrowItem(
            escrow_item_id="ei-hz-45",
            item_type="hazard_insurance",
            annual_amount=720.00,
            due_date="2026-06-01",
            paid_amount=0.0,
            last_paid_date=None,
            payee="State Farm",
            account_no="HI-7744",
            status="pending",
        ))

    def _wire_default_fixtures_if_needed(self) -> None:
        """Populate default world fixture data if the world is effectively empty."""
        if not self._wired and not self.config.loans:
            self._wired_fixtures()
            self._wired = True

    # ------------------------------------------------------------------
    # Public tools
    # ------------------------------------------------------------------

    @tool
    def get_desk_profile(self) -> dict:
        """Read the ServicerProfile: identity, investors, policy windows, today, business-day calendar.

        Args:
            None.

        Returns:
            Dictionary with the full ServicerProfile.
        """
        p = self.config.profile.model_dump()
        p["today"] = self._today()
        return p

    @tool
    def get_reference_data(self, table: str, query: Optional[str] = None, limit: int = 20) -> dict:
        """Resolve a controlled vocabulary or statutory constants table.

        Args:
            table: Reference table name (e.g. loan_statuses, deadline_rules, escrow_item_types).
            query: Optional substring filter on values.
            limit: Max rows to return.

        Returns:
            List envelope of table rows.
        """
        if table not in REFERENCE_TABLES:
            return self._error(
                "unknown_table", "UNKNOWN_TABLE",
                f"The reference table '{table}' does not exist.",
                hint="call get_reference_data with a valid table name",
            )
        rows = REFERENCE_TABLES[table]
        if query:
            rows = [r for r in rows if query in str(r.get("value", r.get("key", "")))]
        return self._list_envelope([dict(r) for r in rows], limit, total_count=len(rows))

    @tool
    def list_loans(self, loan_status: Optional[str] = None, investor_type: Optional[str] = None,
                   delinquent_only: bool = False, next_due_before: Optional[str] = None,
                   limit: int = 20) -> dict:
        """List loans matching filters, each with computed deadline summaries.

        Args:
            loan_status: Filter by loan_status enum.
            investor_type: Filter by investor_type enum.
            delinquent_only: Return only delinquent loans.
            next_due_before: Loans with next_due_date on/before this date (YYYY-MM-DD).
            limit: Max rows to return.

        Returns:
            List of Loan summaries with deadlines.
        """
        loans = list(self.config.loans.values())
        data = []
        for l in loans:
            dd, status = self._computed_loan_delinquency(l)
            if loan_status and status != loan_status:
                continue
            if investor_type and l.investor_type != investor_type:
                continue
            if delinquent_only and dd <= 0:
                continue
            if next_due_before and l.next_due_date > next_due_before:
                continue
            dl = self._deadline_dicts(l)
            data.append({
                "loan_number": l.loan_number,
                "investor_type": l.investor_type,
                "current_principal": l.current_principal,
                "loan_status": status,
                "delinquency_days": dd,
                "next_due_date": l.next_due_date,
                "hazard_insurance_current": l.hazard_insurance_current,
                "force_placed_open": l.force_placed_open,
                "deadlines": dl,
            })
        data.sort(key=lambda x: x["loan_number"])
        return self._list_envelope(data, limit, total_count=len(data))

    @tool
    def get_loan(self, loan_number: str) -> dict:
        """Read the full Loan aggregate with escrow, policies, payments, RESPA requests, etc.

        Args:
            loan_number: 10-digit loan number.

        Returns:
            The full Loan (expanded).
        """
        loan = self.config.loans.get(loan_number)
        if loan is None:
            # allow leading zeros
            loan = self.config.loans.get(loan_number.lstrip("0").rjust(10, "0"))
            if loan is None:
                return self._error("not_found", "LOAN_NOT_FOUND", f"Loan {loan_number} does not exist.", loan_number=loan_number)
            loan_number = loan.loan_number
        d = loan.model_dump()
        # expand escrow
        escrow = self._escrow_for_loan(loan_number)
        if escrow:
            esc_d = escrow.model_dump()
            esc_d["escrow_items"] = [i.model_dump() for i in escrow.escrow_items]
            esc_d["disbursements"] = [
                disp.model_dump()
                for disp in sorted(self.config.escrow_disbursements.values(), key=lambda x: x.disbursement_id)
                if disp.loan_number == loan_number
            ]
            d["escrow_account"] = esc_d
        # hazard policy
        if loan.hazard_policy_id and loan.hazard_policy_id in self.config.hazard_policies:
            hp = self.config.hazard_policies[loan.hazard_policy_id]
            d["hazard_policy"] = hp.model_dump()
        else:
            d["hazard_policy"] = None
        # payments count
        d["payments_count"] = sum(1 for p in self.config.payments.values() if p.loan_number == loan_number)
        # open respa requests
        d["open_respa_requests"] = [
            r.model_dump()
            for r in sorted(self.config.respa_requests.values(), key=lambda x: x.respa_request_id)
            if r.loan_number == loan_number and r.status in ("open", "acknowledged", "corrected")
        ]
        # force-placed records
        d["force_placed_records"] = [
            f.model_dump()
            for f in sorted(self.config.force_placed.values(), key=lambda x: x.fp_id)
            if f.loan_number == loan_number
        ]
        # loss mitigation applications
        d["loss_mitigation_applications"] = [
            a.model_dump()
            for a in sorted(self.config.loss_mitigation_applications.values(), key=lambda x: x.application_id)
            if a.loan_number == loan_number
        ]
        # agreements
        d["loss_mitigation_agreements"] = [
            a.model_dump()
            for a in sorted(self.config.loss_mitigation_agreements.values(), key=lambda x: x.agreement_id)
            if a.loan_number == loan_number
        ]
        # payoffs
        d["payoffs"] = [
            p.model_dump()
            for p in sorted(self.config.payoffs.values(), key=lambda x: x.payoff_request_id)
            if p.loan_number == loan_number
        ]
        # early intervention
        d["early_intervention_notices"] = [
            e.model_dump()
            for e in sorted(self.config.early_interventions.values(), key=lambda x: x.ei_notice_id)
            if e.loan_number == loan_number
        ]
        # compute derived delinquency into the returned copy
        dd, status = self._computed_loan_delinquency(loan)
        d["delinquency_days"] = dd
        d["loan_status"] = status
        # deadlines
        d["deadlines"] = self._deadline_dicts(loan)
        return d

    @tool
    def board_loan(self, loan_number: str, investor_type: str = "conventional", lien_type: str = "first",
                   amortization_type: str = "fixed", note_rate_pct: Optional[float] = None,
                   original_principal: Optional[float] = None, original_term_months: int = 360,
                   origination_date: Optional[str] = None, first_payment_date: Optional[str] = None,
                   scheduled_pi: Optional[float] = None, borrower: Optional[dict] = None,
                   escrow_items: Optional[list] = None) -> dict:
        """Onboard a new mortgage loan with borrower, terms, and initial escrow items.

        Args:
            loan_number: 10-digit loan number (unique).
            investor_type: conventional/fha/va/usda/portfolio.
            lien_type: first/second.
            amortization_type: fixed/adjustable.
            note_rate_pct: Contract rate percentage (> 0).
            original_principal: Original principal (> 0).
            original_term_months: Term in months (120-480).
            origination_date: Origination date.
            first_payment_date: First payment date.
            scheduled_pi: Monthly P+I (> 0).
            borrower: Dict with name, ssn_masked, phone, email, property_address.
            escrow_items: List of initial escrow items.

        Returns:
            The full Loan.
        """
        # Normalize loan number (10 digits)
        if not re.fullmatch(r"\d{10}", loan_number):
            return self._error("invalid_loan_number", "INVALID_LOAN_NUMBER",
                               f"Loan number '{loan_number}' must be 10 digits.", loan_number=loan_number)
        if loan_number in self.config.loans:
            return self._error("duplicate_loan", "DUPLICATE_LOAN",
                               f"Loan {loan_number} already exists.", loan_number=loan_number)
        # Validate enums
        valid_investor = {"conventional", "fha", "va", "usda", "portfolio"}
        valid_lien = {"first", "second"}
        valid_amort = {"fixed", "adjustable"}
        if investor_type not in valid_investor:
            return self._error("invalid_value", "INVALID_VALUE", f"investor_type '{investor_type}' is invalid.", loan_number=loan_number)
        if lien_type not in valid_lien:
            return self._error("invalid_value", "INVALID_VALUE", f"lien_type '{lien_type}' is invalid.", loan_number=loan_number)
        if amortization_type not in valid_amort:
            return self._error("invalid_value", "INVALID_VALUE", f"amortization_type '{amortization_type}' is invalid.", loan_number=loan_number)

        # Validate dates and amounts
        try:
            od = _parse(origination_date) if origination_date else None
            fd = _parse(first_payment_date) if first_payment_date else None
        except ValueError:
            return self._error("invalid_dates", "INVALID_DATES", "Dates must be valid YYYY-MM-DD.", loan_number=loan_number)
        if od is None or fd is None:
            return self._error("invalid_dates", "INVALID_DATES", "origination_date and first_payment_date are required.", loan_number=loan_number)
        if od > fd:
            return self._error("invalid_dates", "INVALID_DATES",
                               "origination_date must be on or before first_payment_date.", loan_number=loan_number)
        if not note_rate_pct or note_rate_pct <= 0:
            return self._error("invalid_rate", "INVALID_RATE", "note_rate_pct must be > 0.", loan_number=loan_number)
        if not original_principal or original_principal <= 0:
            return self._error("invalid_principal", "INVALID_PRINCIPAL", "original_principal must be > 0.", loan_number=loan_number)
        if not (120 <= original_term_months <= 480):
            return self._error("invalid_term", "INVALID_TERM", "original_term_months must be 120-480.", loan_number=loan_number)
        if not scheduled_pi or scheduled_pi <= 0:
            return self._error("invalid_rate", "INVALID_SCHEDULED_PI", "scheduled_pi must be > 0.", loan_number=loan_number)
        if not borrower or not isinstance(borrower, dict) or "name" not in borrower:
            return self._error("missing_borrower", "MISSING_BORROWER", "A borrower with at least 'name' is required.", loan_number=loan_number)

        # Build escrow account if items provided
        escrow_account_id = ""
        if escrow_items:
            escrow_account_id = f"esc-{10000 + len(self.config.escrow_accounts) + 1}"
            items = []
            total_annual = 0.0
            for i, it in enumerate(escrow_items):
                if not isinstance(it, dict):
                    return self._error("invalid_value", "INVALID_VALUE",
                                       "Each escrow item must be an object with item_type/due_date/payee fields.",
                                       loan_number=loan_number)
                item_type = it.get("item_type", "other")
                if item_type not in {"property_tax", "hazard_insurance", "flood_insurance", "pmi", "hoa", "other"}:
                    return self._error("invalid_value", "INVALID_VALUE",
                                       f"escrow item type '{item_type}' is invalid.", loan_number=loan_number)
                annual = float(it.get("annual_amount", 0.0))
                due = it.get("due_date")
                if not due:
                    return self._error("invalid_value", "INVALID_VALUE", "Each escrow item needs a due_date.")
                try:
                    _parse(due)
                except ValueError:
                    return self._error("invalid_dates", "INVALID_DATES", f"escrow item due_date '{due}' invalid.", loan_number=loan_number)
                total_annual += annual
                items.append(EscrowItem(
                    escrow_item_id=it.get("escrow_item_id") or f"ei-{item_type[:3]}-{100 + i}",
                    item_type=item_type,
                    annual_amount=annual,
                    due_date=due,
                    paid_amount=0.0,
                    last_paid_date=None,
                    payee=it.get("payee", ""),
                    account_no=it.get("account_no", ""),
                    status="pending",
                ))
            monthly_escrow = round(total_annual / 12, 2)
            cushion_cap = round(total_annual / 6, 2)
            esc = EscrowAccount(
                escrow_account_id=escrow_account_id,
                loan_number=loan_number,
                escrow_balance=0.0,
                monthly_escrow_payment=monthly_escrow,
                cushion=0.0,
                target_cushion=cushion_cap,
                escrow_items=items,
            )
            self.config.escrow_accounts[escrow_account_id] = esc

        # Determine investor_id
        investor_id = investor_type.upper()
        if investor_type == "conventional":
            investor_id = "FNMA"
        elif investor_type == "fha":
            investor_id = "FHA"
        elif investor_type == "va":
            investor_id = "VA"
        elif investor_type == "usda":
            investor_id = "USDA"
        else:
            investor_id = "PORTFOLIO"

        maturity = _add_months(od, original_term_months)
        loan = Loan(
            loan_number=loan_number,
            investor_id=investor_id,
            investor_type=investor_type,
            lien_type=lien_type,
            amortization_type=amortization_type,
            note_rate_pct=note_rate_pct,
            original_principal=original_principal,
            current_principal=original_principal,
            original_term_months=original_term_months,
            remaining_term_months=original_term_months,
            origination_date=origination_date,
            first_payment_date=first_payment_date,
            maturity_date=_fmt(maturity),
            scheduled_pi=scheduled_pi,
            escrow_account_id=escrow_account_id,
            borrower=Borrower(
                name=borrower.get("name", ""),
                ssn_masked=borrower.get("ssn_masked", ""),
                phone=borrower.get("phone", ""),
                email=borrower.get("email", ""),
                property_address=borrower.get("property_address", ""),
            ),
            loan_status="current",
            delinquency_days=0,
            next_due_date=first_payment_date,
            last_payment_date=None,
            last_payment_amount=0.0,
            pmi_active=False,
            hazard_insurance_current=False,
            force_placed_open=False,
            status="active",
        )
        self.config.loans[loan_number] = loan
        return self.get_loan(loan_number)

    @tool
    def record_payment(self, loan_number: str, amount_received: float, received_date: str,
                       received_by: str = "mail", application_date: Optional[str] = None,
                       payment_period: Optional[str] = None, payoff_flag: bool = False) -> dict:
        """Receive and apply a borrower payment to fees, interest, escrow, then principal.

        Args:
            loan_number: 10-digit loan number.
            amount_received: Payment amount (> 0).
            received_date: Date received.
            received_by: mail/ach/wire/lockbox.
            application_date: Date applied (defaults to received_date).
            payment_period: YYYY-MM period the payment applies to.
            payoff_flag: Whether this is a payoff payment.

        Returns:
            The applied Payment with remaining_principal_after and delinquency_status_after.
        """
        loan = self.config.loans.get(loan_number)
        if loan is None:
            return self._error("not_found", "LOAN_NOT_FOUND", f"Loan {loan_number} does not exist.", loan_number=loan_number)
        if amount_received is None or amount_received <= 0:
            return self._error("negative_amount", "NEGATIVE_AMOUNT", "amount_received must be > 0.", loan_number=loan_number)
        if received_by not in {"mail", "ach", "wire", "lockbox"}:
            return self._error("invalid_value", "INVALID_VALUE", f"received_by '{received_by}' is invalid.", loan_number=loan_number)
        try:
            rd = _parse(received_date)
        except ValueError:
            return self._error("invalid_dates", "INVALID_DATES", f"received_date '{received_date}' invalid.", loan_number=loan_number)

        # Determine application date
        app_date = received_date
        if application_date:
            app_date = application_date
        try:
            ad = _parse(app_date)
        except ValueError:
            return self._error("invalid_dates", "INVALID_DATES", f"application_date '{app_date}' invalid.", loan_number=loan_number)

        # Determine payment period
        if payment_period:
            pp = payment_period
        else:
            pp = f"{rd.year:04d}-{rd.month:02d}"

        # payment period must match current period in which payment is received (the period prior to next_due_date)
        # Determine expected payment period: month before next_due_date
        nd = _parse(loan.next_due_date)
        expected_period = f"{nd.year:04d}-{nd.month:02d}"
        if pp != expected_period:
            return self._error(
                "invalid_payment_period", "PAYMENT_PERIOD_MISMATCH",
                "The received amount does not match the scheduled amount for the current payment period; review before applying.",
                loan_number=loan_number,
                hint="run compute_late_fee to verify grace/late-fee state",
            )

        # Check for already applied payment for same period
        for p in self.config.payments.values():
            if p.loan_number == loan_number and p.payment_period == pp and p.status == "applied":
                return self._error("already_applied", "ALREADY_APPLIED",
                                   f"A payment for period {pp} has already been applied.", loan_number=loan_number)

        # Compute application components
        # Scheduled amount for the period: scheduled_pi + monthly_escrow
        escrow = self._escrow_for_loan(loan_number)
        monthly_escrow = escrow.monthly_escrow_payment if escrow else 0.0
        scheduled_total = loan.scheduled_pi + monthly_escrow
        monthly_interest = round(loan.current_principal * loan.note_rate_pct / 100 / 12, 2)

        # Late fee: charged only if received after grace date for the period
        late_fee = 0.0
        grace_days = int(self.config.profile.policy_windows.get("late_fee_grace_days", 15))
        period_due = _add_months(nd, -1)
        grace_date = period_due + timedelta(days=grace_days)
        if rd > grace_date:
            late_fee = round(loan.late_fee_amount, 2)

        # Apply: fees (late fee), then interest, then escrow, then principal
        fees_applied = 0.0
        late_fee_charged = 0.0
        remaining = amount_received
        if late_fee > 0:
            fees_applied = min(late_fee, remaining)
            late_fee_charged = fees_applied
            remaining -= fees_applied

        interest_applied = min(monthly_interest, remaining)
        remaining -= interest_applied

        escrow_applied = min(monthly_escrow, remaining)
        remaining -= escrow_applied

        principal_applied = min(loan.scheduled_pi, remaining)
        remaining -= principal_applied

        applied_amount = amount_received - remaining
        unapplied_balance = remaining

        # Update loan
        loan.current_principal = round(loan.current_principal - principal_applied, 2)
        loan.remaining_term_months = max(0, loan.remaining_term_months - 1)
        loan.last_payment_date = _fmt(ad)
        loan.last_payment_amount = applied_amount
        loan.unapplied_funds = round(loan.unapplied_funds + unapplied_balance, 2)

        # Advance next_due_date by one month
        if amount_received >= scheduled_total * 0.99:
            loan.next_due_date = _fmt(_add_months(nd, 1))
        # If payment fully covered current period (scheduled total received), reset delinquency
        if amount_received >= scheduled_total * 0.99:
            loan.delinquency_days = 0
            loan.loan_status = self._derive_loan_status(0)

        self._refresh_loan_delinquency(loan)

        # Update escrow balance with escrow contribution
        if escrow:
            escrow.escrow_balance = round(escrow.escrow_balance + escrow_applied, 2)

        # Build payment record
        pid = self._next_id("payment_seq", "pymt", 8)
        remaining_principal_after = round(loan.current_principal, 2)
        pmt = Payment(
            payment_id=pid,
            loan_number=loan_number,
            received_date=_fmt(rd),
            received_by=received_by,
            amount_received=amount_received,
            application_date=_fmt(ad),
            applied_amount=round(applied_amount, 2),
            principal=round(principal_applied, 2),
            interest=round(interest_applied, 2),
            escrow=round(escrow_applied, 2),
            fees_applied=round(fees_applied, 2),
            late_fee_charged=round(late_fee_charged, 2),
            unapplied_balance=round(unapplied_balance, 2),
            payment_period=pp,
            payoff_flag=payoff_flag,
            status="applied",
            remaining_principal_after=remaining_principal_after,
            delinquency_status_after=loan.loan_status.upper(),
        )
        self.config.payments[pid] = pmt

        result = pmt.model_dump()
        result["delinquency_status_after"] = loan.loan_status.upper()
        result["next_due_date"] = loan.next_due_date
        return result

    @tool
    def get_payment(self, payment_id: str) -> dict:
        """Read a single Payment by id.

        Args:
            payment_id: Unique payment id.

        Returns:
            The Payment.
        """
        pmt = self.config.payments.get(payment_id)
        if pmt is None:
            return self._error("not_found", "PAYMENT_NOT_FOUND", f"Payment {payment_id} does not exist.", payment_id=payment_id)
        return pmt.model_dump()

    @tool
    def list_payments(self, loan_number: str, payment_period: Optional[str] = None,
                      status: Optional[str] = None, limit: int = 20) -> dict:
        """List payments for a loan filtered by period/status.

        Args:
            loan_number: 10-digit loan number.
            payment_period: Filter by YYYY-MM period.
            status: Filter by payment status.
            limit: Max rows to return.

        Returns:
            List of payments.
        """
        payments = [p for p in self.config.payments.values() if p.loan_number == loan_number]
        if payment_period:
            payments = [p for p in payments if p.payment_period == payment_period]
        if status:
            payments = [p for p in payments if p.status == status]
        payments.sort(key=lambda p: p.received_date)
        data = [
            {
                "payment_id": p.payment_id,
                "loan_number": p.loan_number,
                "received_date": p.received_date,
                "amount_received": p.amount_received,
                "application_date": p.application_date,
                "applied_amount": p.applied_amount,
                "status": p.status,
                "payment_period": p.payment_period,
                "remaining_principal_after": p.remaining_principal_after,
            }
            for p in payments
        ]
        return self._list_envelope(data, limit, loan_number=loan_number, total_count=len(data))

    @tool
    def compute_late_fee(self, loan_number: str, as_of: Optional[str] = None) -> dict:
        """Dry-run the late fee for a loan as of a date.

        Args:
            loan_number: 10-digit loan number.
            as_of: Date to evaluate (YYYY-MM-DD); defaults to today.

        Returns:
            Whether a late fee applies and the amount.
        """
        loan = self.config.loans.get(loan_number)
        if loan is None:
            return self._error("not_found", "LOAN_NOT_FOUND", f"Loan {loan_number} does not exist.", loan_number=loan_number)
        eval_date = as_of or self._today()
        try:
            ed = _parse(eval_date)
        except ValueError:
            return self._error("invalid_dates", "INVALID_DATES", f"as_of '{as_of}' invalid.", loan_number=loan_number)
        grace_days = int(self.config.profile.policy_windows.get("late_fee_grace_days", 15))
        nd = _parse(loan.next_due_date)
        period_due = _add_months(nd, -1)
        grace_date = period_due + timedelta(days=grace_days)
        applies = ed > grace_date
        charged = round(loan.late_fee_amount, 2) if applies else 0.0
        return {
            "loan_number": loan_number,
            "as_of": eval_date,
            "late_fee_applies": applies,
            "late_fee_charged": charged,
            "grace_date": _fmt(grace_date),
            "next_due_date": loan.next_due_date,
        }

    @tool
    def get_escrow_account(self, loan_number: str) -> dict:
        """Read the EscrowAccount with items and disbursement history.

        Args:
            loan_number: 10-digit loan number.

        Returns:
            The full EscrowAccount.
        """
        escrow = self._escrow_for_loan(loan_number)
        if escrow is None:
            return self._error("no_escrow", "NO_ESCROW_ACCOUNT", f"Loan {loan_number} has no escrow account.", loan_number=loan_number)
        d = escrow.model_dump()
        d["escrow_items"] = [i.model_dump() for i in escrow.escrow_items]
        d["disbursements"] = [
            disp.model_dump()
            for disp in sorted(self.config.escrow_disbursements.values(), key=lambda x: x.disbursement_id)
            if disp.loan_number == loan_number
        ]
        return d

    @tool
    def run_escrow_analysis(self, loan_number: str, computation_year_end: str,
                            projected_annual_disbursements: float,
                            shortage_repayment_months: int = 12) -> dict:
        """Run the annual escrow analysis for a computation year.

        Args:
            loan_number: 10-digit loan number.
            computation_year_end: End of computation year (YYYY-MM-DD).
            projected_annual_disbursements: Projected total disbursements for next year.
            shortage_repayment_months: Months to repay a shortage (default 12).

        Returns:
            The EscrowAnalysis.
        """
        loan = self.config.loans.get(loan_number)
        if loan is None:
            return self._error("not_found", "LOAN_NOT_FOUND", f"Loan {loan_number} does not exist.", loan_number=loan_number)
        escrow = self._escrow_for_loan(loan_number)
        if escrow is None:
            return self._error("no_escrow", "NO_ESCROW_ACCOUNT", f"Loan {loan_number} has no escrow account.", loan_number=loan_number)
        # validate year
        try:
            cy_end = _parse(computation_year_end)
        except ValueError:
            return self._error("invalid_year", "INVALID_COMPUTATION_YEAR",
                               f"The computation year {computation_year_end} is invalid.", loan_number=loan_number)
        if escrow.computation_year_end and escrow.computation_year_end != computation_year_end:
            return self._error("invalid_year", "INVALID_COMPUTATION_YEAR",
                               f"The computation year {computation_year_end} is not the current cycle.", loan_number=loan_number)
        # require disbursements recorded for the computation year
        if escrow.computation_year_end:
            cy_start = _parse(escrow.computation_year_start)
            had_disbursement = any(
                d.loan_number == loan_number and cy_start <= _parse(d.disbursement_date) <= cy_end
                for d in self.config.escrow_disbursements.values()
            )
        else:
            # Fresh escrow account with no prior computation year: allow starting a cycle.
            had_disbursement = True
        if not had_disbursement:
            return self._error("escrow_disbursements_missing", "ESCROW_DISBURSEMENTS_MISSING",
                               "No disbursements recorded for the computation year; run them first.", loan_number=loan_number)
        # Validate amounts before allocating any id / writing state
        if projected_annual_disbursements is None or projected_annual_disbursements < 0:
            return self._error("invalid_value", "INVALID_VALUE",
                               "projected_annual_disbursements must be >= 0.", loan_number=loan_number,
                               projected_annual_disbursements=projected_annual_disbursements)
        if shortage_repayment_months is None or shortage_repayment_months < 1:
            return self._error("invalid_value", "INVALID_VALUE",
                               "shortage_repayment_months must be >= 1.", loan_number=loan_number,
                               shortage_repayment_months=shortage_repayment_months)

        cushion_cap = round(projected_annual_disbursements / 6, 2)
        monthly = escrow.monthly_escrow_payment
        months_in_year = 12
        total_contributions = round(monthly * months_in_year, 2)
        projected_balance = round(escrow.escrow_balance + total_contributions - projected_annual_disbursements, 2)
        shortage = 0.0
        surplus = 0.0
        if projected_balance < cushion_cap:
            shortage = round(cushion_cap - projected_balance, 2)
        elif projected_balance > cushion_cap:
            surplus = round(projected_balance - cushion_cap, 2)

        # Adjusted monthly payment
        adjusted = monthly
        if shortage > 0:
            adjusted = round(monthly + shortage / shortage_repayment_months, 2)
        elif surplus > 0:
            adjusted = round(monthly - surplus / 12, 2)
            adjusted = max(adjusted, 0.0)

        prior = escrow.monthly_escrow_payment
        statement_due = cy_end + timedelta(days=int(self.config.profile.policy_windows.get("escrow_statement_days", 30)))

        analysis_id = self._next_id("analysis_seq", "anl", 6)
        anl = EscrowAnalysis(
            analysis_id=analysis_id,
            loan_number=loan_number,
            computation_year_start=escrow.computation_year_start or "2025-01-01",
            computation_year_end=computation_year_end,
            analysis_date=self._today(),
            projected_annual_disbursements=projected_annual_disbursements,
            total_contributions_collected=total_contributions,
            cushion_cap=cushion_cap,
            projected_balance=projected_balance,
            surplus=surplus,
            shortage=shortage,
            shortage_repayment_months=shortage_repayment_months,
            adjusted_monthly_escrow_payment=adjusted,
            prior_monthly_escrow_payment=prior,
            annual_statement_due_date=_fmt(statement_due),
            status="analysis_complete",
        )
        self.config.escrow_analyses[analysis_id] = anl

        # Update escrow account
        escrow.monthly_escrow_payment = adjusted
        escrow.target_cushion = cushion_cap
        escrow.current_shortage = shortage
        escrow.current_surplus = surplus
        escrow.latest_analysis_id = analysis_id
        escrow.next_analysis_date = _fmt(_add_months(cy_end, 12) + timedelta(days=30))

        # Surplus refund behavior: under $50 is auto-refunded; $50+ is refundable on request.
        surplus_refund = None
        if surplus > 0:
            if surplus < 50:
                escrow.escrow_balance = round(escrow.escrow_balance + surplus, 2)
                surplus_refund = round(surplus, 2)
                escrow.current_surplus = 0.0
            else:
                surplus_refund = "refundable_on_request"

        result = anl.model_dump()
        result["surplus_refund"] = surplus_refund
        result["escrow_balance_after_surplus"] = escrow.escrow_balance
        return result

    @tool
    def record_escrow_disbursement(self, loan_number: str, escrow_item_id: str, amount: float,
                                   payee: str, disbursement_date: str, reference_no: str = "") -> dict:
        """Cut an escrow disbursement for an item on its due date.

        Args:
            loan_number: 10-digit loan number.
            escrow_item_id: Escrow item to pay.
            amount: Disbursement amount (> 0).
            payee: Payee.
            disbursement_date: Date of disbursement.
            reference_no: Check/ACH reference.

        Returns:
            The EscrowDisbursement.
        """
        escrow = self._escrow_for_loan(loan_number)
        if escrow is None:
            return self._error("no_escrow", "NO_ESCROW_ACCOUNT", f"Loan {loan_number} has no escrow account.", loan_number=loan_number)
        item = None
        for it in escrow.escrow_items:
            if it.escrow_item_id == escrow_item_id:
                item = it
                break
        if item is None:
            return self._error("item_not_found", "ESCROW_ITEM_NOT_FOUND",
                               f"Escrow item {escrow_item_id} not found on loan {loan_number}.", loan_number=loan_number,
                               escrow_item_id=escrow_item_id)
        try:
            dd = _parse(disbursement_date)
        except ValueError:
            return self._error("invalid_dates", "INVALID_DATES", f"disbursement_date '{disbursement_date}' invalid.", loan_number=loan_number)
        if _parse(item.due_date) > dd:
            return self._error("item_not_due", "ITEM_NOT_DUE",
                               f"Escrow item {escrow_item_id} is not due until {item.due_date}.", loan_number=loan_number,
                               escrow_item_id=escrow_item_id, due_date=item.due_date)
        if amount is None or amount <= 0:
            return self._error("invalid_amount", "INVALID_AMOUNT", "amount must be > 0.", loan_number=loan_number)
        if escrow.escrow_balance < amount:
            return self._error("insufficient_escrow", "INSUFFICIENT_ESCROW",
                               f"Escrow balance {escrow.escrow_balance:.2f} is less than the disbursement amount {amount:.2f}.",
                               loan_number=loan_number, escrow_balance=escrow.escrow_balance)

        # Reduce escrow balance, mark item paid
        escrow.escrow_balance = round(escrow.escrow_balance - amount, 2)
        item.paid_amount = round(item.paid_amount + amount, 2)
        item.last_paid_date = _fmt(dd)
        item.status = "disbursed"

        disp_id = self._next_id("disbursement_seq", "disp", 8)
        disp = EscrowDisbursement(
            disbursement_id=disp_id,
            loan_number=loan_number,
            escrow_item_id=escrow_item_id,
            item_type=item.item_type,
            disbursement_date=_fmt(dd),
            amount=amount,
            payee=payee,
            reference_no=reference_no,
            status="prepared",
        )
        self.config.escrow_disbursements[disp_id] = disp
        return disp.model_dump()

    @tool
    def list_escrow_disbursements(self, loan_number: str, status: Optional[str] = None,
                                  from_date: Optional[str] = None, to_date: Optional[str] = None,
                                  limit: int = 20) -> dict:
        """List escrow disbursements by loan/status/date range.

        Args:
            loan_number: 10-digit loan number.
            status: Filter by status.
            from_date: Disbursement date >= this.
            to_date: Disbursement date <= this.
            limit: Max rows to return.

        Returns:
            List of disbursements.
        """
        disps = [d for d in self.config.escrow_disbursements.values() if d.loan_number == loan_number]
        if status:
            disps = [d for d in disps if d.status == status]
        if from_date:
            disps = [d for d in disps if d.disbursement_date >= from_date]
        if to_date:
            disps = [d for d in disps if d.disbursement_date <= to_date]
        disps.sort(key=lambda d: d.disbursement_date)
        data = [d.model_dump() for d in disps]
        return self._list_envelope(data, limit, loan_number=loan_number, total_count=len(data))

    @tool
    def record_hazard_policy(self, loan_number: str, carrier: str, policy_number: str,
                             coverage_amount: float, effective_date: str, expiration_date: str,
                             evidence_received_date: str) -> dict:
        """Record the borrower's hazard policy evidence; terminate + refund any open force-placed.

        Args:
            loan_number: 10-digit loan number.
            carrier: Insurance carrier.
            policy_number: Policy number.
            coverage_amount: Coverage amount (> 0).
            effective_date: Policy effective date.
            expiration_date: Policy expiration date (> today).
            evidence_received_date: Date evidence received.

        Returns:
            The HazardPolicy (and force-placed termination if any).
        """
        loan = self.config.loans.get(loan_number)
        if loan is None:
            return self._error("not_found", "LOAN_NOT_FOUND", f"Loan {loan_number} does not exist.", loan_number=loan_number)
        try:
            ed = _parse(effective_date)
            xd = _parse(expiration_date)
            erd = _parse(evidence_received_date)
        except ValueError:
            return self._error("invalid_dates", "INVALID_DATES", "Dates must be valid YYYY-MM-DD.", loan_number=loan_number)
        if xd <= self._now():
            return self._error("future_lapse", "COVERAGE_WOULD_LAPSE",
                               f"The policy expiration date {expiration_date} is in the past.", loan_number=loan_number)
        if not coverage_amount or coverage_amount <= 0:
            return self._error("invalid_coverage", "INVALID_COVERAGE", "coverage_amount must be > 0.", loan_number=loan_number)

        policy_id = self._next_id("policy_seq", "hp", 7)
        hp = HazardPolicy(
            hazard_policy_id=policy_id,
            loan_number=loan_number,
            carrier=carrier,
            policy_number=policy_number,
            coverage_amount=coverage_amount,
            effective_date=_fmt(ed),
            expiration_date=_fmt(xd),
            evidence_received_date=_fmt(erd),
            evidence_valid=True,
            premium_escrow=True,
            force_placed=False,
            status="active",
        )
        self.config.hazard_policies[policy_id] = hp
        loan.hazard_insurance_current = True
        loan.hazard_policy_id = policy_id

        # Terminate + refund any open force-placed
        termination_result = None
        if loan.force_placed_open:
            for fp in self.config.force_placed.values():
                if fp.loan_number == loan_number and fp.status in ("notice_sent", "eligible_to_place", "placed", "notice_pending"):
                    fp.status = "terminated"
                    fp.termination_date = _fmt(erd)
                    fp.borrower_policy_received_date = _fmt(erd)
                    if fp.annual_premium:
                        coeff_eff = _parse(fp.policy_effective_date) if fp.policy_effective_date else erd
                        daily_premium = fp.annual_premium / 365.0
                        refund_days = max(0, (erd - coeff_eff).days)
                        refund = round(daily_premium * refund_days, 2)
                    else:
                        refund = 0.0
                    fp.refund_amount = refund
                    termination_result = {
                        "fp_id": fp.fp_id,
                        "termination_date": _fmt(erd),
                        "refund_amount": refund,
                    }
            loan.force_placed_open = False

        result = hp.model_dump()
        if termination_result:
            result["force_placed_terminated"] = termination_result
        return result

    @tool
    def initiate_force_placed(self, loan_number: str, coverage_lapse_date: str,
                              notice_sent_date: str, notice_tracking_no: str) -> dict:
        """Given a coverage lapse, send the §1024.37 notice and open the force-placed record.

        Args:
            loan_number: 10-digit loan number.
            coverage_lapse_date: Date coverage lapsed.
            notice_sent_date: Date the §1024.37 notice was sent.
            notice_tracking_no: Tracking number of the notice.

        Returns:
            The ForcePlacedInsurance record.
        """
        loan = self.config.loans.get(loan_number)
        if loan is None:
            return self._error("not_found", "LOAN_NOT_FOUND", f"Loan {loan_number} does not exist.", loan_number=loan_number)
        if loan.hazard_insurance_current:
            return self._error("coverage_in_force", "COVERAGE_IN_FORCE",
                               f"Loan {loan_number} has current hazard insurance; force-placed is not warranted.",
                               loan_number=loan_number)
        # check no existing notice
        for fp in self.config.force_placed.values():
            if fp.loan_number == loan_number and fp.status in ("notice_sent", "eligible_to_place", "placed", "notice_pending"):
                return self._error("notice_already_sent", "NOTICE_ALREADY_SENT",
                                   f"A force-placed notice has already been sent for loan {loan_number}.", loan_number=loan_number)
        try:
            _parse(coverage_lapse_date)
            ns = _parse(notice_sent_date)
        except ValueError:
            return self._error("invalid_dates", "INVALID_DATES", "Dates must be valid YYYY-MM-DD.", loan_number=loan_number)
        fp_days = int(self.config.profile.policy_windows.get("force_placed_notice_days", 45))
        eligible = ns + timedelta(days=fp_days)

        fp_id = self._next_id("fp_seq", "fp", 5)
        fp = ForcePlacedInsurance(
            fp_id=fp_id,
            loan_number=loan_number,
            hazard_policy_id=None,
            coverage_lapse_date=coverage_lapse_date,
            notice_sent_date=notice_sent_date,
            notice_tracking_no=notice_tracking_no,
            force_place_eligible_date=_fmt(eligible),
            force_placed_date=None,
            carrier=None,
            annual_premium=None,
            policy_effective_date=None,
            policy_expiration_date=None,
            borrower_policy_received_date=None,
            termination_date=None,
            refund_amount=None,
            status="notice_sent",
        )
        self.config.force_placed[fp_id] = fp
        loan.force_placed_open = True
        return fp.model_dump()

    @tool
    def place_force_placed_insurance(self, fp_id: str, carrier: str, annual_premium: float,
                                     policy_effective_date: str, policy_expiration_date: str) -> dict:
        """Place the carrier's force-placed policy on/after the eligible date.

        Args:
            fp_id: Force-placed id.
            carrier: Force-placed carrier.
            annual_premium: Annual premium (> 0).
            policy_effective_date: Policy effective date (>= eligible date).
            policy_expiration_date: Policy expiration date.

        Returns:
            The ForcePlacedInsurance record.
        """
        fp = self.config.force_placed.get(fp_id)
        if fp is None:
            return self._error("not_found", "FORCE_PLACED_NOT_FOUND", f"Force-placed record {fp_id} does not exist.", fp_id=fp_id)
        if fp.status not in ("notice_sent", "eligible_to_place"):
            return self._error("already_placed", "ALREADY_PLACED",
                               f"Force-placed record {fp_id} is already in status '{fp.status}'.", fp_id=fp_id)
        try:
            ed = _parse(policy_effective_date)
            xd = _parse(policy_expiration_date)
        except ValueError:
            return self._error("invalid_dates", "INVALID_DATES", "Dates must be valid YYYY-MM-DD.", fp_id=fp_id)
        eligible = _parse(fp.force_place_eligible_date)
        if ed < eligible:
            return self._error("too_early", "FORCE_PLACE_TOO_EARLY",
                               f"Force-placed may not be charged before {fp.force_place_eligible_date} (45 days after notice).",
                               fp_id=fp_id, force_place_eligible_date=fp.force_place_eligible_date)
        if not annual_premium or annual_premium <= 0:
            return self._error("invalid_premium", "INVALID_PREMIUM", "annual_premium must be > 0.", fp_id=fp_id)
        fp.carrier = carrier
        fp.annual_premium = annual_premium
        fp.policy_effective_date = _fmt(ed)
        fp.policy_expiration_date = _fmt(xd)
        fp.force_placed_date = _fmt(ed)
        fp.status = "placed"
        loan = self.config.loans.get(fp.loan_number)
        if loan:
            loan.force_placed_open = True
        return fp.model_dump()

    @tool
    def list_force_placed(self, loan_number: str, status: Optional[str] = None, limit: int = 20) -> dict:
        """Inspect open force-placed insurance records.

        Args:
            loan_number: 10-digit loan number.
            status: Filter by status.
            limit: Max rows to return.

        Returns:
            List of force-placed records.
        """
        fps = [f for f in self.config.force_placed.values() if f.loan_number == loan_number]
        if status:
            fps = [f for f in fps if f.status == status]
        fps.sort(key=lambda f: f.fp_id)
        data = [
            {
                "fp_id": f.fp_id,
                "coverage_lapse_date": f.coverage_lapse_date,
                "notice_sent_date": f.notice_sent_date,
                "force_place_eligible_date": f.force_place_eligible_date,
                "force_placed_date": f.force_placed_date,
                "status": f.status,
                "carrier": f.carrier,
                "annual_premium": f.annual_premium,
            }
            for f in fps
        ]
        return self._list_envelope(data, limit, loan_number=loan_number, total_count=len(data))

    @tool
    def log_respa_request(self, loan_number: str, type: str, error_category: str = "other",
                          content: Optional[str] = None, received_date: Optional[str] = None,
                          channel: str = "mail", extension_applied: bool = False,
                          extension_reason: Optional[str] = None) -> dict:
        """Record a borrower's written error notice or information request under §1024.35.

        Args:
            loan_number: 10-digit loan number.
            type: error or request_for_information.
            error_category: Error category.
            content: The borrower's written content.
            received_date: Date received.
            channel: mail/fax/portal.
            extension_applied: Whether the 45-business-day extension is applied.
            extension_reason: Reason for extension (required if applied).

        Returns:
            The RESPARequest with clocks set.
        """
        loan = self.config.loans.get(loan_number)
        if loan is None:
            return self._error("not_found", "LOAN_NOT_FOUND", f"Loan {loan_number} does not exist.", loan_number=loan_number)
        if type not in ("error", "request_for_information"):
            return self._error("invalid_type", "INVALID_TYPE", f"RESPA type '{type}' is invalid.", loan_number=loan_number)
        if not content:
            return self._error("missing_info", "MISSING_INFO", "Content is required for a RESPA request.", loan_number=loan_number)
        if channel not in ("mail", "fax", "portal"):
            return self._error("invalid_value", "INVALID_VALUE", f"channel '{channel}' is invalid.", loan_number=loan_number)
        valid_categories = {"escrow_analysis", "payment_application", "payoff_statement",
                            "force_placed_insurance", "servicing_transfer", "other"}
        if error_category not in valid_categories:
            return self._error("invalid_value", "INVALID_VALUE", f"error_category '{error_category}' is invalid.", loan_number=loan_number)
        if extension_applied:
            valid_reasons = {"catastrophic_event", "servicing_transfer_in_progress", "borrower_request"}
            if not extension_reason or extension_reason not in valid_reasons:
                return self._error("invalid_value", "INVALID_EXTENSION_REASON",
                                   f"extension_reason '{extension_reason}' is invalid; use one of {sorted(valid_reasons)}.",
                                   loan_number=loan_number)
        rd_str = received_date or self._today()
        try:
            rd = _parse(rd_str)
        except ValueError:
            return self._error("invalid_dates", "INVALID_DATES", f"received_date '{received_date}' invalid.", loan_number=loan_number)
        ack_biz = int(self.config.profile.policy_windows.get("respa_acknowledge_biz_days", 5))
        resp_biz = int(self.config.profile.policy_windows.get("respa_response_biz_days", 30))
        ext_biz = int(self.config.profile.policy_windows.get("respa_response_ext_biz_days", 45))
        ack_due = add_business_days(self._cal(), _fmt(rd), ack_biz)
        resp_due = add_business_days(self._cal(), _fmt(rd), resp_biz)

        rq_id = self._next_id("respa_seq", "rq", 7)
        resp_due_ext = None
        if extension_applied:
            resp_due_ext = add_business_days(self._cal(), _fmt(rd), ext_biz)

        rq = RESPARequest(
            respa_request_id=rq_id,
            loan_number=loan_number,
            type=type,
            error_category=error_category,
            borrower_name=loan.borrower.name,
            content=content,
            received_date=_fmt(rd),
            channel=channel,
            acknowledge_due_date=ack_due,
            acknowledge_date=None,
            response_due_date=resp_due,
            extension_applied=extension_applied,
            extension_reason=extension_reason,
            response_due_date_ext=resp_due_ext,
            resolution=None,
            resolution_date=None,
            status="open",
        )
        self.config.respa_requests[rq_id] = rq
        return rq.model_dump()

    @tool
    def respond_to_respa_request(self, respa_request_id: str, resolution: Optional[str] = None,
                                 resolution_date: Optional[str] = None,
                                 corrected_amount: Optional[float] = None) -> dict:
        """Acknowledge and resolve a RESPA request.

        Args:
            respa_request_id: RESPA request id.
            resolution: Written resolution provided to the borrower.
            resolution_date: Date resolved.
            corrected_amount: Corrected amount applied to the account.

        Returns:
            The updated RESPARequest.
        """
        rq = self.config.respa_requests.get(respa_request_id)
        if rq is None:
            return self._error("not_found", "RESPA_REQUEST_NOT_FOUND",
                               f"RESPA request {respa_request_id} does not exist.", respa_request_id=respa_request_id)
        rd = resolution_date or self._today()
        try:
            rdate = _parse(rd)
        except ValueError:
            return self._error("invalid_dates", "INVALID_DATES", f"resolution_date '{resolution_date}' invalid.",
                               respa_request_id=respa_request_id)
        # acknowledge if not done
        if rq.status == "open":
            rq.acknowledge_date = self._today()
            rq.status = "acknowledged"
        # apply correction if any
        if corrected_amount is not None:
            loan = self.config.loans.get(rq.loan_number)
            if loan:
                if rq.error_category == "escrow_analysis":
                    esc = self._escrow_for_loan(rq.loan_number)
                    if esc:
                        esc.escrow_balance = round(esc.escrow_balance + corrected_amount, 2)
                elif rq.error_category == "payment_application":
                    loan.current_principal = round(loan.current_principal + corrected_amount, 2)
            rq.status = "corrected"
        # resolve
        rq.resolution = resolution
        rq.resolution_date = _fmt(rdate)
        # response due date
        resp_due = rq.response_due_date_ext if (rq.extension_applied and rq.response_due_date_ext) else rq.response_due_date
        rq.status = "responded"
        result = rq.model_dump()
        result["late_response_flag"] = bool(rdate > _parse(resp_due))
        result["response_due_date"] = resp_due
        result["acknowledge_date"] = rq.acknowledge_date
        return result

    @tool
    def list_respa_requests(self, loan_number: str, status: Optional[str] = None,
                            due_before: Optional[str] = None, limit: int = 20) -> dict:
        """List RESPA requests by loan/status/due_before.

        Args:
            loan_number: 10-digit loan number.
            status: Filter by status.
            due_before: Requests with response_due_date <= this date.
            limit: Max rows to return.

        Returns:
            List of RESPA requests.
        """
        reqs = [r for r in self.config.respa_requests.values() if r.loan_number == loan_number]
        if status:
            reqs = [r for r in reqs if r.status == status]
        if due_before:
            reqs = [r for r in reqs if r.response_due_date <= due_before]
        reqs.sort(key=lambda r: r.received_date)
        data = [
            {
                "respa_request_id": r.respa_request_id,
                "type": r.type,
                "error_category": r.error_category,
                "received_date": r.received_date,
                "acknowledge_due_date": r.acknowledge_due_date,
                "acknowledge_date": r.acknowledge_date,
                "response_due_date": r.response_due_date,
                "response_due_date_ext": r.response_due_date_ext,
                "status": r.status,
            }
            for r in reqs
        ]
        return self._list_envelope(data, limit, loan_number=loan_number, total_count=len(data))

    @tool
    def issue_early_intervention_notice(self, loan_number: str, method: str = "written",
                                        notice_date: Optional[str] = None) -> dict:
        """Issue the §1024.39 early-intervention notice on a loan > 36 days delinquent.

        Args:
            loan_number: 10-digit loan number.
            method: written or live_contact.
            notice_date: Date the notice was provided.

        Returns:
            The EarlyIntervention record.
        """
        if method not in ("written", "live_contact"):
            return self._error("invalid_value", "INVALID_VALUE",
                               f"method '{method}' is invalid; use 'written' or 'live_contact'.", loan_number=loan_number)
        nd_str = notice_date or self._today()
        try:
            nd = _parse(nd_str)
        except ValueError:
            return self._error("invalid_dates", "INVALID_DATES", f"notice_date '{notice_date}' invalid.", loan_number=loan_number)
        loan = self.config.loans.get(loan_number)
        if loan is None:
            return self._error("not_found", "LOAN_NOT_FOUND", f"Loan {loan_number} does not exist.", loan_number=loan_number)
        dd, _ = self._computed_loan_delinquency(loan)
        if dd <= 36:
            return self._error("not_delinquent", "NOT_DELINQUENT",
                               f"Loan {loan_number} is not more than 36 days delinquent.",
                               loan_number=loan_number, delinquency_days=dd)
        # check existing notice
        for ei in self.config.early_interventions.values():
            if ei.loan_number == loan_number and ei.status in ("due", "issued"):
                return self._error("already_issued", "ALREADY_ISSUED",
                                   f"An early-intervention notice has already been issued for loan {loan_number}.",
                                   loan_number=loan_number)
        first_delinquency = loan.next_due_date
        ei_day = int(self.config.profile.policy_windows.get("early_intervention_day", 36))
        ei_deadline_day = int(self.config.profile.policy_windows.get("early_intervention_deadline_day", 45))
        fd = _parse(first_delinquency)
        notice_due = fd + timedelta(days=ei_day)
        accomplished = fd + timedelta(days=ei_deadline_day)

        ei_id = self._next_id("ei_seq", "ei", 6)
        ei = EarlyIntervention(
            ei_notice_id=ei_id,
            loan_number=loan_number,
            first_delinquency_date=first_delinquency,
            delinquency_days=dd,
            method=method,
            notice_date=_fmt(nd),
            notice_due_date=_fmt(notice_due),
            accomplished_by_date=_fmt(accomplished),
            housing_counselor_referral=True,
            status="issued",
        )
        self.config.early_interventions[ei_id] = ei
        return ei.model_dump()

    @tool
    def submit_loss_mitigation_application(self, loan_number: str, received_date: Optional[str] = None,
                                           hardship: Optional[str] = None) -> dict:
        """Record a borrower's loss-mitigation application (initially incomplete).

        Args:
            loan_number: 10-digit loan number.
            received_date: Date received.
            hardship: Borrower's hardship statement.

        Returns:
            The LossMitigationApplication.
        """
        loan = self.config.loans.get(loan_number)
        if loan is None:
            return self._error("not_found", "LOAN_NOT_FOUND", f"Loan {loan_number} does not exist.", loan_number=loan_number)
        # compute delinquency in place (authoring/precondition check): use stored dd from seeded state
        dd, _ = self._computed_loan_delinquency(loan)
        if dd <= 0:
            return self._error("not_in_default", "NOT_IN_DEFAULT",
                               f"Loan {loan_number} is not in default.", loan_number=loan_number)
        # check existing open application
        for app in self.config.loss_mitigation_applications.values():
            if app.loan_number == loan_number and app.status in ("incomplete", "complete_pending_docs", "complete", "under_review"):
                return self._error("duplicate", "DUPLICATE_APPLICATION",
                                   f"Loan {loan_number} already has an open loss-mitigation application.",
                                   loan_number=loan_number)
        if not hardship:
            return self._error("missing_info", "MISSING_HARDSHIP", "hardship is required.", loan_number=loan_number)
        rd_str = received_date or self._today()
        try:
            rd = _parse(rd_str)
        except ValueError:
            return self._error("invalid_dates", "INVALID_DATES", f"received_date '{received_date}' invalid.", loan_number=loan_number)

        app_id = self._next_id("lm_seq", "lm", 6)
        app = LossMitigationApplication(
            application_id=app_id,
            loan_number=loan_number,
            received_date=_fmt(rd),
            status="incomplete",
            completeness_date=None,
            evaluation_due_date=None,
            evaluation_date=None,
            evaluation_result=None,
            hardship=hardship,
            appeal_eligible=True,
        )
        self.config.loss_mitigation_applications[app_id] = app
        return app.model_dump()

    @tool
    def complete_loss_mitigation_application(self, application_id: str,
                                             completeness_date: Optional[str] = None) -> dict:
        """Mark a loss-mitigation application complete and set the 30-day evaluation deadline.

        Args:
            application_id: Loss-mitigation application id.
            completeness_date: Date the application became complete (defaults to today).

        Returns:
            The updated LossMitigationApplication.
        """
        app = self.config.loss_mitigation_applications.get(application_id)
        if app is None:
            return self._error("not_found", "APPLICATION_NOT_FOUND",
                               f"Application {application_id} does not exist.", application_id=application_id)
        if app.status not in ("incomplete", "complete_pending_docs"):
            return self._error("not_in_progress", "APPLICATION_NOT_IN_PROGRESS",
                               f"Application {application_id} is in status '{app.status}' and cannot be marked complete.",
                               application_id=application_id)
        cd_str = completeness_date or self._today()
        try:
            cd = _parse(cd_str)
        except ValueError:
            return self._error("invalid_dates", "INVALID_DATES",
                               f"completeness_date '{completeness_date}' invalid.", application_id=application_id)
        eval_days = int(self.config.profile.policy_windows.get("loss_mitigation_eval_days", 30))
        app.completeness_date = _fmt(cd)
        app.evaluation_due_date = _fmt(cd + timedelta(days=eval_days))
        app.status = "complete"
        return app.model_dump()

    @tool
    def evaluate_loss_mitigation_application(self, application_id: str, evaluation_result: str,
                                             evaluation_date: Optional[str] = None,
                                             offer: Optional[dict] = None) -> dict:
        """Evaluate a complete loss-mitigation application within 30 days of completeness.

        Args:
            application_id: Loss-mitigation application id.
            evaluation_result: approved/denied/offer_made.
            evaluation_date: Date evaluated.
            offer: Offer terms if offer_made.

        Returns:
            The updated application.
        """
        app = self.config.loss_mitigation_applications.get(application_id)
        if app is None:
            return self._error("not_found", "APPLICATION_NOT_FOUND",
                               f"Application {application_id} does not exist.", application_id=application_id)
        if app.status not in ("complete", "under_review"):
            return self._error("incomplete", "APPLICATION_INCOMPLETE",
                               f"Application {application_id} is not complete; cannot evaluate.",
                               application_id=application_id)
        if evaluation_result not in ("approved", "denied", "offer_made"):
            return self._error("invalid_value", "INVALID_RESULT", f"evaluation_result '{evaluation_result}' is invalid.",
                               application_id=application_id)
        if evaluation_result == "offer_made" and not offer:
            return self._error("missing_info", "MISSING_OFFER", "An offer is required when result is offer_made.",
                               application_id=application_id)
        ed_str = evaluation_date or self._today()
        try:
            edate = _parse(ed_str)
        except ValueError:
            return self._error("invalid_dates", "INVALID_DATES", f"evaluation_date '{evaluation_date}' invalid.",
                               application_id=application_id)
        app.evaluation_date = _fmt(edate)
        app.evaluation_result = evaluation_result
        app.status = "evaluated"
        result = app.model_dump()
        if edate > _parse(app.evaluation_due_date):
            result["overdue_flag"] = True
        else:
            result["overdue_flag"] = False
        if offer:
            result["offer"] = offer
        return result

    @tool
    def record_loss_mitigation_agreement(self, application_id: str, agreement_type: str,
                                         terms: Optional[dict] = None, start_date: Optional[str] = None,
                                         end_date: Optional[str] = None) -> dict:
        """Accept the served option into a forbearance/modification/repayment agreement.

        Args:
            application_id: Application id with an offer.
            agreement_type: forbearance/loan_modification/repayment_plan/short_sale/deed_in_lieu.
            terms: Agreement terms.
            start_date: Agreement start date.
            end_date: Agreement end date.

        Returns:
            The LossMitigationAgreement.
        """
        app = self.config.loss_mitigation_applications.get(application_id)
        if app is None:
            return self._error("not_found", "APPLICATION_NOT_FOUND",
                               f"Application {application_id} does not exist.", application_id=application_id)
        if app.evaluation_result != "offer_made":
            return self._error("no_offer", "NO_OFFER",
                               f"Application {application_id} has no offer to accept.", application_id=application_id)
        valid_types = {"forbearance", "loan_modification", "repayment_plan", "short_sale", "deed_in_lieu"}
        if agreement_type not in valid_types:
            return self._error("invalid_terms", "INVALID_TERMS", f"agreement_type '{agreement_type}' is invalid.",
                               application_id=application_id)
        # Validate terms are numeric before allocating any id / writing state
        if terms is not None:
            if isinstance(terms, bool) or not isinstance(terms, dict):
                return self._error("invalid_terms", "INVALID_TERMS", "terms must be a mapping of numeric values.",
                                   application_id=application_id)
            for k, v in terms.items():
                if isinstance(v, bool) or not isinstance(v, (int, float)):
                    return self._error("invalid_terms", "INVALID_TERMS",
                                       f"term '{k}' must be a numeric value, got {v!r}.", application_id=application_id)
        sd_str = start_date or self._today()
        ed_str = end_date or ""
        try:
            sd = _parse(sd_str)
        except ValueError:
            return self._error("invalid_dates", "INVALID_DATES", f"start_date '{start_date}' invalid.", application_id=application_id)
        if not ed_str:
            return self._error("invalid_terms", "INVALID_TERMS", "end_date is required.", application_id=application_id)
        try:
            ed = _parse(ed_str)
        except ValueError:
            return self._error("invalid_dates", "INVALID_DATES", f"end_date '{end_date}' invalid.", application_id=application_id)
        if ed <= sd:
            return self._error("invalid_terms", "INVALID_TERMS", "end_date must be after start_date.", application_id=application_id)

        ag_id = self._next_id("ag_seq", "ag", 6)
        loan = self.config.loans.get(app.loan_number)
        next_pmt = _add_months(sd, 1)
        ag = LossMitigationAgreement(
            agreement_id=ag_id,
            loan_number=app.loan_number,
            application_id=application_id,
            type=agreement_type,
            terms=terms or {},
            start_date=_fmt(sd),
            end_date=_fmt(ed),
            status="accepted",
            next_payment_date=_fmt(next_pmt),
        )
        self.config.loss_mitigation_agreements[ag_id] = ag

        # Update loan status
        if loan:
            if agreement_type in ("forbearance", "repayment_plan"):
                loan.loan_status = "forbearance"
            elif agreement_type == "loan_modification":
                loan.loan_status = "modified"

        result = ag.model_dump()
        if loan:
            result["loan_status_after"] = loan.loan_status
        return result

    @tool
    def create_payoff_request(self, loan_number: str, requested_by: str = "Borrower",
                              request_date: Optional[str] = None) -> dict:
        """Record a payoff request and set the 5-business-day statement deadline.

        Args:
            loan_number: 10-digit loan number.
            requested_by: Who requested the payoff.
            request_date: Date requested.

        Returns:
            The Payoff request.
        """
        loan = self.config.loans.get(loan_number)
        if loan is None:
            return self._error("not_found", "LOAN_NOT_FOUND", f"Loan {loan_number} does not exist.", loan_number=loan_number)
        if loan.loan_status == "paid_in_full":
            return self._error("paid_in_full", "ALREADY_PAID_IN_FULL",
                               f"Loan {loan_number} is already paid in full.", loan_number=loan_number)
        rd_str = request_date or self._today()
        try:
            rd = _parse(rd_str)
        except ValueError:
            return self._error("invalid_dates", "INVALID_DATES", f"request_date '{request_date}' invalid.", loan_number=loan_number)
        stmt_days = int(self.config.profile.policy_windows.get("payoff_statement_days", 5))
        stmt_due = add_business_days(self._cal(), _fmt(rd), stmt_days)

        po_id = self._next_id("payoff_seq", "po", 7)
        po = Payoff(
            payoff_request_id=po_id,
            loan_number=loan_number,
            request_date=_fmt(rd),
            requested_by=requested_by,
            statement_due_date=stmt_due,
            statement_issue_date=None,
            good_through_date=None,
            payoff_amount=None,
            principal_due=None,
            accrued_interest=None,
            per_diem_interest=None,
            escrow_balance=None,
            fees_due=None,
            unpaid_late_fees=None,
            status="requested",
        )
        self.config.payoffs[po_id] = po
        return po.model_dump()

    @tool
    def generate_payoff_statement(self, payoff_request_id: str, per_diem_interest: Optional[float] = None,
                                  good_through_date: Optional[str] = None) -> dict:
        """Produce the itemized payoff statement with principal, interest, escrow, fees.

        Args:
            payoff_request_id: Payoff request id.
            per_diem_interest: Daily interest rate.
            good_through_date: Good-through date (defaults to statement_issue_date + 30 days).

        Returns:
            The itemized Payoff statement.
        """
        po = self.config.payoffs.get(payoff_request_id)
        if po is None:
            return self._error("not_found", "PAYOFF_REQUEST_NOT_FOUND",
                               f"Payoff request {payoff_request_id} does not exist.", payoff_request_id=payoff_request_id)
        if po.status != "requested":
            return self._error("not_found", "PAYOFF_ALREADY_ISSUED",
                               f"Payoff request {payoff_request_id} is already in status '{po.status}'.",
                               payoff_request_id=payoff_request_id)
        loan = self.config.loans.get(po.loan_number)
        issue_date = self._today()
        good_days = int(self.config.profile.policy_windows.get("payoff_good_through_days", 30))
        if good_through_date:
            try:
                _parse(good_through_date)
            except ValueError:
                return self._error("invalid_dates", "INVALID_DATES",
                                   f"good_through_date '{good_through_date}' invalid.",
                                   payoff_request_id=payoff_request_id)
            gtd = good_through_date
        else:
            gtd = _fmt(_parse(issue_date) + timedelta(days=good_days))

        principal_due = round(loan.current_principal, 2)
        escrow_balance = 0.0
        esc = self._escrow_for_loan(po.loan_number)
        if esc:
            escrow_balance = round(esc.escrow_balance, 2)
        fees_due = 0.0
        unpaid_late_fees = 0.0
        if loan.delinquency_days > int(self.config.profile.policy_windows.get("late_fee_grace_days", 15)):
            unpaid_late_fees = round(loan.late_fee_amount, 2)
        pd = per_diem_interest if per_diem_interest is not None else round(principal_due * loan.note_rate_pct / 100 / 365, 2)
        if loan.last_payment_date:
            days_since = (_parse(gtd) - _parse(loan.last_payment_date)).days
        else:
            days_since = (_parse(gtd) - _parse(loan.first_payment_date)).days
        accrued = round(pd * max(days_since, 0), 2)
        payoff_amount = round(principal_due + accrued + escrow_balance + fees_due + unpaid_late_fees, 2)

        po.statement_issue_date = _fmt(_parse(issue_date))
        po.good_through_date = gtd
        po.payoff_amount = payoff_amount
        po.principal_due = principal_due
        po.accrued_interest = accrued
        po.per_diem_interest = pd
        po.escrow_balance = escrow_balance
        po.fees_due = fees_due
        po.unpaid_late_fees = unpaid_late_fees
        po.status = "statement_issued"
        return po.model_dump()

    @tool
    def list_deadlines(self, loan_number: Optional[str] = None, category: Optional[str] = None,
                       horizon_days: int = 30, include_overdue: bool = True, limit: int = 50) -> dict:
        """List derived dated-obligation inventory computed from today's date.

        Args:
            loan_number: 10-digit loan number (all loans if null).
            category: Filter by deadline category.
            horizon_days: Include deadlines due within this many days from today.
            include_overdue: Include overdue deadlines.
            limit: Max rows to return.

        Returns:
            List of Deadline rows.
        """
        loans = list(self.config.loans.values())
        if loan_number:
            loan = self.config.loans.get(loan_number)
            if loan is None:
                loan = self.config.loans.get(loan_number.lstrip("0").rjust(10, "0"))
            if loan is None:
                return self._error("not_found", "LOAN_NOT_FOUND", f"Loan {loan_number} does not exist.", loan_number=loan_number)
            loans = [loan]
        all_deadlines = []
        for l in loans:
            # compute deadlines using a copy that reflects derived delinquency without writing state
            dd, status = self._computed_loan_delinquency(l)
            loan_view = l
            dl_list = self._deadlines_for_loan(loan_view)
            for dl in dl_list:
                if category and dl.category != category:
                    continue
                all_deadlines.append(dl)
        # filter by horizon and overdue
        filtered = []
        for dl in all_deadlines:
            if dl.days_remaining < 0 and not include_overdue:
                continue
            if dl.status == "satisfied":
                filtered.append(dl)
                continue
            if dl.days_remaining > horizon_days:
                continue
            filtered.append(dl)
        filtered.sort(key=lambda d: (d.due_date, d.deadline_id))
        data = [d.model_dump() for d in filtered]
        env = {
            "object": "list",
            "has_more": len(data) > limit,
            "total_count": len(data),
            "data": data[:limit],
        }
        if loan_number:
            env["loan_number"] = loan_number
        return env

    @tool
    def check_compliance(self, loan_number: Optional[str] = None, horizon_days: int = 60) -> dict:
        """Audit sweep recomputing every clock and returning violations/warnings.

        Args:
            loan_number: 10-digit loan number (all loans if null).
            horizon_days: Look-ahead window in days.

        Returns:
            Compliance report with violations and warnings.
        """
        loans = list(self.config.loans.values())
        if loan_number:
            loan = self.config.loans.get(loan_number)
            if loan is None:
                loan = self.config.loans.get(loan_number.lstrip("0").rjust(10, "0"))
            if loan is None:
                return self._error("not_found", "LOAN_NOT_FOUND", f"Loan {loan_number} does not exist.", loan_number=loan_number)
            loans = [loan]
        violations = []
        warnings = []
        for l in loans:
            dd, status = self._computed_loan_delinquency(l)
            if loan_number is not None and l is loans[0]:
                pass
            for dl in self._deadlines_for_loan(l):
                if dl.status == "satisfied":
                    continue
                item = {
                    "obligation": dl.obligation,
                    "regulation": dl.regulation,
                    "basis_date": dl.basis_date,
                    "due_date": dl.due_date,
                    "status": dl.status,
                    "days_remaining": dl.days_remaining,
                }
                if dl.days_remaining < 0:
                    item["status"] = "violation"
                    violations.append(item)
                elif dl.days_remaining <= horizon_days:
                    warnings.append(item)
        return {
            "as_of": self._today(),
            "loan_number": loan_number,
            "violations": violations,
            "warnings": warnings,
        }


TOOL_CLASS = MortgageServicingDesk