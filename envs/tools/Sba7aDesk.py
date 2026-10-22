"""SBA 7(a) Guaranteed-Loan Origination & Servicing Desk."""

from datetime import date, timedelta
from typing import Dict, List, Optional, Union

from pydantic import BaseModel, Field

from src.utils.decorator import tool

# ---------------------------------------------------------------------------
# Date / math helpers (deterministic, no wall clock)
# ---------------------------------------------------------------------------


def _parse(iso: str) -> date:
    return date.fromisoformat(iso.split("T")[0][:10])


def _strict_date(iso: str) -> Optional[date]:
    """Return the parsed date, or None if the string is not a valid ISO date."""
    if not isinstance(iso, str) or not iso:
        return None
    try:
        return date.fromisoformat(iso.split("T")[0][:10])
    except ValueError:
        return None


def _add_months(d: date, months: int) -> date:
    m = d.month - 1 + months
    year = d.year + m // 12
    month = m % 12 + 1
    leap = (year % 4 == 0 and year % 100 != 0) or (year % 400 == 0)
    days_in = [31, 29 if leap else 28, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31]
    day = min(d.day, days_in[month - 1])
    return date(year, month, day)


def _add_days(iso: str, days: int) -> str:
    return (_parse(iso) + timedelta(days=days)).isoformat()


def _gen_business(year: int) -> List[str]:
    out = []
    d = date(year, 1, 1)
    while d.year == year:
        if d.weekday() < 5:
            out.append(d.isoformat())
        d += timedelta(days=1)
    return out


BUSINESS_CAL = _gen_business(2028)


def _following_month(yyyymm: str) -> str:
    y, m = int(yyyymm[:4]), int(yyyymm[5:7])
    if m == 12:
        return f"{y + 1}-01"
    return f"{y}-{m + 1:02d}"


def _due_business_day(report_month: str, calendar: List[str]) -> str:
    fm = _following_month(report_month)
    days = [d for d in calendar if d.startswith(fm)]
    if len(days) >= 15:
        return days[14]
    return f"{fm}-15"


def _monthly_payment(principal: float, annual_pct: float, n: int) -> float:
    if n <= 0:
        return 0.0
    r = annual_pct / 100.0 / 12.0
    if r == 0:
        return principal / n
    return principal * r / (1 - (1 + r) ** -n)


def _split_payment(outstanding: float, rate_pct: float, amount: float, late_fee: float):
    late = min(max(late_fee, 0.0), amount)
    avail = amount - late
    interest = min(outstanding * rate_pct / 100.0 / 12.0, avail)
    avail -= interest
    principal = min(outstanding, avail)
    avail -= principal
    return late, interest, principal, avail


def _err(typ: str, code: str, message: str, **extra) -> dict:
    body = {"type": typ, "code": code, "message": message}
    body.update(extra)
    return {"error": body}


def _blend_guarantee(principal: float) -> float:
    if principal <= 150000:
        return 0.85
    return (150000 * 0.85 + (principal - 150000) * 0.75) / principal


def _guaranty_fee_pct(balance: float) -> float:
    if balance <= 150000:
        return 0.0
    if balance <= 700000:
        return 0.03
    return 0.035


# ---------------------------------------------------------------------------
# Database schema
# ---------------------------------------------------------------------------


class DeskProfile(BaseModel):
    desk_id: str = Field(default="desk-7a-001", description="Unique desk identifier.")
    lender_name: str = Field(default="Example Community Bank", description="Participating 7(a) lender.")
    sba_lender_id: str = Field(default="LEND000123", description="SBA-assigned lender id.")
    prime_rate_pct: float = Field(default=8.00, description="Seeded prime index.")
    guarantee_schedule: List[dict] = Field(default_factory=lambda: [
        {"up_to": 150000, "guarantee_pct": 0.85},
        {"above": 150000, "guarantee_pct": 0.75},
    ], description="SOP guarantee schedule.")
    guaranty_fee_schedule: List[dict] = Field(default_factory=lambda: [
        {"to": 150000, "fee_pct": 0.0},
        {"from": 150000, "to": 700000, "fee_pct": 0.03},
        {"from": 700000, "to": 1000000, "fee_pct": 0.035},
        {"from": 1000000, "fee_pct": 0.035},
    ], description="Upfront guaranty fee schedule on guaranteed portion.")
    maturity_windows: Dict[str, int] = Field(default_factory=lambda: {
        "working_capital": 84, "equipment": 120,
        "real_estate_acquisition": 300, "real_estate_construction": 300,
    }, description="Max term months per use of proceeds.")
    annual_service_fee_pct: float = Field(default=0.50, description="Annual service fee pct.")
    servicing_report_due_day: int = Field(default=15, description="Form 1502 due day.")
    guaranty_purchase_payment_days: int = Field(default=60, description="SBA payment window days.")
    business_day_calendar: List[str] = Field(default_factory=lambda: list(BUSINESS_CAL),
                                             description="Business day dates.")


class ReferenceTable(BaseModel):
    table: str = Field(..., description="Table name.")
    code: str = Field(..., description="Row code.")
    description: str = Field(default="", description="Human-readable description.")
    attributes: Dict[str, Union[str, int, float]] = Field(default_factory=dict,
                                                          description="Key-value attributes.")
    is_terminal: bool = Field(default=False, description="Terminal/ineligible flag.")


class SmallBusiness(BaseModel):
    business_id: str = Field(..., description="Unique borrower id.")
    legal_name: str = Field(..., description="Legal name.")
    dba_name: Optional[str] = Field(default=None, description="DBA name.")
    ein_masked: str = Field(..., description="Masked EIN.")
    naics_code: str = Field(..., description="6-digit NAICS code.")
    avg_annual_receipts_usd: float = Field(default=0.0, ge=0, description="3-yr avg receipts.")
    employee_count: int = Field(default=0, ge=0, description="Headcount.")
    business_type: str = Field(..., description="Legal form.")
    located_in_us: bool = Field(default=True, description="Located in US.")
    eligible_industry_flag: bool = Field(default=True, description="Industry eligible.")
    size_standard_code: str = Field(default="", description="Looked-up size standard code.")
    size_qualifies: bool = Field(default=False, description="Meets size standard.")
    active: bool = Field(default=True, description="Active flag.")


class BorrowerPrincipal(BaseModel):
    principal_id: str = Field(..., description="Unique principal id.")
    business_id: str = Field(..., description="Owning SmallBusiness id.")
    full_name: str = Field(..., description="Full legal name.")
    role: str = Field(..., description="owner/guarantor.")
    ownership_pct: float = Field(default=0.0, ge=0, le=100, description="Ownership percentage.")
    has_form_413: bool = Field(default=False, description="Form 413 on file.")
    has_form_912: bool = Field(default=False, description="Form 912 on file.")
    is_guarantor: bool = Field(default=False, description="Derived guarantor flag.")
    personal_net_worth_usd: float = Field(default=0.0, ge=0, description="Personal net worth.")
    active: bool = Field(default=True, description="Active flag.")


class LoanApplication(BaseModel):
    application_id: str = Field(..., description="Unique application id.")
    business_id: str = Field(..., description="Applying SmallBusiness id.")
    principal_ids: List[str] = Field(default_factory=list, description="Attached principal ids.")
    loan_program: str = Field(default="7a", description="Always 7a.")
    subtype: Optional[str] = Field(default=None, description="subtype.")
    requested_amount_usd: float = Field(default=0.0, ge=0, description="Requested amount.")
    term_months: int = Field(default=0, ge=0, description="Requested term months.")
    use_of_proceeds_code: str = Field(default="", description="Use of proceeds code.")
    interest_type: str = Field(default="variable", description="fixed/variable.")
    status: str = Field(default="draft", description="Application status.")
    size_qualifies: Optional[bool] = Field(default=None, description="Size determination.")
    business_type_eligible: Optional[bool] = Field(default=None, description="Type determination.")
    use_of_proceeds_eligible: Optional[bool] = Field(default=None, description="UOP determination.")
    credit_elsewhere_finding: Optional[str] = Field(default=None, description="Credit elsewhere finding.")
    sba_authorization_number: Optional[str] = Field(default=None, description="SBA auth number.")
    sba_authorization_date: Optional[str] = Field(default=None, description="SBA auth date.")
    decline_reason: Optional[str] = Field(default=None, description="Decline reason.")
    submitted_at: Optional[str] = Field(default=None, description="SBA submission timestamp.")
    approved_at: Optional[str] = Field(default=None, description="Internal approval timestamp.")
    notes: Optional[str] = Field(default=None, description="Credit notes.")


class Loan(BaseModel):
    loan_id: str = Field(..., description="Unique loan id.")
    application_id: str = Field(..., description="Originating application id.")
    business_id: str = Field(..., description="Borrowing SmallBusiness id.")
    principal_usd: float = Field(default=0.0, ge=0, description="Principal amount.")
    closing_date: Optional[str] = Field(default=None, description="Closing date.")
    first_payment_date: Optional[str] = Field(default=None, description="First payment due date.")
    maturity_date: Optional[str] = Field(default=None, description="Maturity date.")
    interest_rate_pct: float = Field(default=0.0, ge=0, description="Capped rate.")
    interest_type: str = Field(default="variable", description="fixed/variable.")
    payment_amount_usd: float = Field(default=0.0, ge=0, description="Level P&I payment.")
    scheduled_payments: int = Field(default=0, ge=0, description="Total scheduled payments.")
    guarantee_pct: float = Field(default=0.0, ge=0, le=1, description="Guarantee percentage.")
    guaranteed_balance: float = Field(default=0.0, ge=0, description="Guaranteed principal.")
    unguaranteed_balance: float = Field(default=0.0, ge=0, description="Unguaranteed principal.")
    upfront_guaranty_fee_usd: float = Field(default=0.0, ge=0, description="Upfront guaranty fee.")
    annual_service_fee_pct: float = Field(default=0.0, ge=0, description="Service fee pct.")
    service_fee_applicable: bool = Field(default=False, description="Service fee applies.")
    service_fee_due: float = Field(default=0.0, ge=0, description="Monthly service fee.")
    status: str = Field(default="closed", description="Loan status.")
    delinquency_days: int = Field(default=0, ge=0, description="Days past due.")
    next_payment_due_date: Optional[str] = Field(default=None, description="Next payment due.")
    last_payment_date: Optional[str] = Field(default=None, description="Last payment date.")
    unapplied_funds: float = Field(default=0.0, ge=0, description="Unapplied funds.")
    disbursed_amount_usd: Optional[float] = Field(default=None, description="Disbursed amount.")
    disbursement_date: Optional[str] = Field(default=None, description="Disbursement date.")
    outstanding_principal_usd: float = Field(default=0.0, ge=0, description="Outstanding principal.")


class Payment(BaseModel):
    payment_id: str = Field(..., description="Unique payment id.")
    loan_id: str = Field(..., description="Owning Loan id.")
    received_date: str = Field(..., description="Date funds received.")
    amount_usd: float = Field(default=0.0, ge=0, description="Total remitted.")
    principal: float = Field(default=0.0, ge=0, description="Principal applied.")
    interest: float = Field(default=0.0, ge=0, description="Interest applied.")
    late_fee: float = Field(default=0.0, ge=0, description="Late fee collected.")
    unapplied_balance: float = Field(default=0.0, ge=0, description="Unapplied portion.")
    status: str = Field(default="applied", description="received/applied/returned.")
    applied_at: Optional[str] = Field(default=None, description="Applied timestamp.")


class ServicingReport(BaseModel):
    report_id: str = Field(..., description="Unique report id.")
    loan_id: str = Field(..., description="Loan covered.")
    report_month: str = Field(..., description="YYYY-MM report period.")
    guaranteed_balance_outstanding: float = Field(default=0.0, ge=0, description="Guaranteed balance.")
    borrower_payments_received: float = Field(default=0.0, ge=0, description="Payments in month.")
    new_guaranty_purchases_usd: float = Field(default=0.0, ge=0, description="New purchases in month.")
    service_fee_usd: float = Field(default=0.0, ge=0, description="Monthly service fee on guaranteed balance.")
    status: str = Field(default="pending", description="pending/filed/corrected.")
    due_date: str = Field(..., description="Due date.")
    filed_date: Optional[str] = Field(default=None, description="Filed date.")
    correction_reason: Optional[str] = Field(default=None, description="Correction reason.")


class Default(BaseModel):
    default_id: str = Field(..., description="Unique default id.")
    loan_id: str = Field(..., description="Loan in default.")
    default_date: str = Field(..., description="Default declared date.")
    reason: str = Field(..., description="Default reason.")
    demand_notice_sent_date: Optional[str] = Field(default=None, description="Demand notice date.")
    liquidation_start_date: Optional[str] = Field(default=None, description="Liquidation start.")
    liquidation_complete_date: Optional[str] = Field(default=None, description="Liquidation complete.")
    gross_net_liquidation_proceeds_usd: Optional[float] = Field(default=None, description="Net proceeds.")
    liquidation_expenses_usd: Optional[float] = Field(default=None, description="Liquidation expenses.")
    status: str = Field(default="noticed", description="noticed/liquidation/liquidation_complete.")


class GuarantyPurchase(BaseModel):
    purchase_id: str = Field(..., description="Unique purchase id.")
    loan_id: str = Field(..., description="Loan purchased.")
    default_id: str = Field(..., description="Driving default id.")
    purchase_request_date: str = Field(..., description="Form 750 filed date.")
    guaranteed_amount_claimed_usd: float = Field(default=0.0, ge=0, description="Claimed guaranteed balance.")
    sba_review_status: str = Field(default="submitted", description="submitted/sba_approved/paid/denied/partial.")
    sba_paid_amount_usd: Optional[float] = Field(default=None, description="SBA paid amount.")
    sba_payment_date: Optional[str] = Field(default=None, description="SBA payment date.")
    denial_reason: Optional[str] = Field(default=None, description="Denial reason.")
    status: str = Field(default="requested", description="requested/approved/paid/denied.")
    payment_due_window_date: Optional[str] = Field(default=None, description="SBA payment window date.")


class Deadline(BaseModel):
    deadline_id: str = Field(..., description="Unique derived deadline id.")
    category: str = Field(..., description="Deadline category.")
    subject_type: str = Field(..., description="Subject type.")
    subject_id: str = Field(..., description="Subject record id.")
    basis_date: str = Field(..., description="Basis date.")
    due_date: str = Field(..., description="Due date.")
    days_remaining: int = Field(..., description="Days remaining.")
    status: str = Field(..., description="open/overdue.")
    consequence: str = Field(..., description="Consequence.")


# ---------------------------------------------------------------------------
# Reference data seed
# ---------------------------------------------------------------------------


def _build_reference() -> Dict[str, ReferenceTable]:
    ref = {}
    size_standards = {
        "236220": ("Commercial construction", {"employee_limit": 1250}),
        "311420": ("Fruit and vegetable canning", {"employee_limit": 750}),
        "339910": ("Jewelry and silverware mfg", {"employee_limit": 500}),
        "423420": ("Industrial equipment wholesale", {"employee_limit": 250}),
        "445110": ("Supermarkets", {"employee_limit": 60}),
        "451110": ("Sporting goods stores", {"employee_limit": 40}),
        "517312": ("Wireless carriers", {"employee_limit": 1500}),
        "541511": ("Custom computer programming", {"employee_limit": 150}),
        "561320": ("Temp employment services", {"employee_limit": 75}),
        "713940": ("Fitness centers", {"employee_limit": 15}),
        "721110": ("Hotels", {"employee_limit": 8}),
        "722511": ("Full-service restaurants", {"employee_limit": 8}),
    }
    for code, (desc, attrs) in size_standards.items():
        ref[f"size_standards:{code}"] = ReferenceTable(
            table="size_standards", code=code, description=desc, attributes=dict(attrs))

    business_types = ["corporation", "s_corp", "llc", "partnership", "sole_proprietorship",
                      "limited_partnership", "nonprofit", "tribal_entity"]
    for bt in business_types:
        ref[f"business_types:{bt}"] = ReferenceTable(table="business_types", code=bt, description=bt)

    ineligible = ["speculation", "gambling", "lending", "passive_investment", "pyramid_scheme",
                  "life_coaching_only", "religious_teaching", "political_activity",
                  "government_contract_facade", "illegal_activity"]
    for bt in ineligible:
        ref[f"ineligible_business_types:{bt}"] = ReferenceTable(
            table="ineligible_business_types", code=bt, description=f"Ineligible: {bt}", is_terminal=True)

    use_codes = ["working_capital", "equipment", "real_estate_acquisition", "real_estate_construction",
                 "refinance", "acquisition_of_concern", "inventory", "fixtures_furnishings"]
    for uc in use_codes:
        ref[f"use_of_proceeds_codes:{uc}"] = ReferenceTable(table="use_of_proceeds_codes", code=uc, description=uc)

    ref["interest_cap_rules:rule"] = ReferenceTable(table="interest_cap_rules", code="rule",
        description="Interest rate cap rules",
        attributes={"min_amount": 25000, "short_term_months": 84,
                    "short_cap_spread_bps": 225, "long_cap_spread_bps": 275})
    ref["guarantee_schedule:t1"] = ReferenceTable(table="guarantee_schedule", code="t1",
        description="Guarantee up to 150k", attributes={"up_to": 150000, "guarantee_pct": 0.85})
    ref["guarantee_schedule:t2"] = ReferenceTable(table="guarantee_schedule", code="t2",
        description="Guarantee above 150k", attributes={"above": 150000, "guarantee_pct": 0.75})

    fee_tiers = [
        ("f1", "Up to 150k", {"to": 150000, "fee_pct": 0.0}),
        ("f2", "150k-700k", {"from": 150000, "to": 700000, "fee_pct": 0.03}),
        ("f3", "700k-1M", {"from": 700000, "to": 1000000, "fee_pct": 0.035}),
        ("f4", "over 1M", {"from": 1000000, "fee_pct": 0.035}),
    ]
    for code, desc, attrs in fee_tiers:
        ref[f"guaranty_fee_schedule:{code}"] = ReferenceTable(
            table="guaranty_fee_schedule", code=code, description=desc, attributes=dict(attrs))

    mat_windows = {"working_capital": 84, "equipment": 120,
                   "real_estate_acquisition": 300, "real_estate_construction": 300,
                   "refinance": 120, "acquisition_of_concern": 120, "inventory": 84,
                   "fixtures_furnishings": 120}
    for uc, lim in mat_windows.items():
        ref[f"maturity_windows:{uc}"] = ReferenceTable(table="maturity_windows", code=uc,
            description=f"Max term {lim} months", attributes={"max_term_months": lim})

    default_reasons = ["payment_default", "bankruptcy", "fraud", "abandonment", "death_of_principal", "other"]
    for r in default_reasons:
        ref[f"default_reasons:{r}"] = ReferenceTable(table="default_reasons", code=r, description=r)

    loan_statuses = ["closed", "disbursed", "servicing", "default", "liquidation",
                     "guaranty_purchase_requested", "guaranty_paid", "paid_in_full", "charged_off"]
    for s in loan_statuses:
        ref[f"loan_statuses:{s}"] = ReferenceTable(
            table="loan_statuses", code=s, description=s,
            is_terminal=s in ("guaranty_paid", "paid_in_full", "charged_off"))

    app_statuses = ["draft", "eligibility_under_review", "approved_internally", "submitted_to_sba",
                    "sba_authorized", "declined", "withdrawn"]
    for s in app_statuses:
        ref[f"application_statuses:{s}"] = ReferenceTable(
            table="application_statuses", code=s, description=s,
            is_terminal=s in ("declined", "withdrawn"))

    return ref


# ---------------------------------------------------------------------------
# Seed fixtures
# ---------------------------------------------------------------------------

_TERM1 = 120
_RATE1 = 10.75
_P1 = 500000.0


def _seed_state() -> dict:
    businesses = {
        "biz-000091": SmallBusiness(
            business_id="biz-000091", legal_name="Acme Manufacturing LLC", dba_name="Acme",
            ein_masked="XX-XXXX123", naics_code="339910", avg_annual_receipts_usd=2500000.0,
            employee_count=120, business_type="llc", located_in_us=True,
            eligible_industry_flag=True, size_standard_code="339910", size_qualifies=True, active=True),
        "biz-000092": SmallBusiness(
            business_id="biz-000092", legal_name="Beta Supermarkets Inc", dba_name="Beta Market",
            ein_masked="XX-XXXX456", naics_code="445110", avg_annual_receipts_usd=1800000.0,
            employee_count=30, business_type="corporation", located_in_us=True,
            eligible_industry_flag=True, size_standard_code="445110", size_qualifies=True, active=True),
    }
    principals = {
        "prin-000001": BorrowerPrincipal(
            principal_id="prin-000001", business_id="biz-000091", full_name="Jane Smith", role="owner",
            ownership_pct=60.0, has_form_413=True, has_form_912=True, is_guarantor=True,
            personal_net_worth_usd=1200000.0, active=True),
        "prin-000002": BorrowerPrincipal(
            principal_id="prin-000002", business_id="biz-000092", full_name="John Doe", role="owner",
            ownership_pct=50.0, has_form_413=True, has_form_912=True, is_guarantor=True,
            personal_net_worth_usd=800000.0, active=True),
    }

    def _mk_app(aid, biz, status, uop, term, amt, interest="variable", auth=None, auth_date=None,
                size=True, type_ok=True, uop_ok=True, ce="cannot_obtain"):
        return LoanApplication(
            application_id=aid, business_id=biz, principal_ids=[p for p, v in principals.items() if v.business_id == biz],
            requested_amount_usd=amt, term_months=term, use_of_proceeds_code=uop,
            interest_type=interest, status=status, size_qualifies=size,
            business_type_eligible=type_ok, use_of_proceeds_eligible=uop_ok,
            credit_elsewhere_finding=ce, sba_authorization_number=auth,
            sba_authorization_date=auth_date)

    applications = {
        "app-7a-000101": _mk_app("app-7a-000101", "biz-000091", "sba_authorized", "equipment", _TERM1, _P1,
                                 auth="SBA-AUTH-88231", auth_date="2028-05-20"),
        "app-7a-000102": _mk_app("app-7a-000102", "biz-000092", "eligibility_under_review", "working_capital", 84, 100000.0),
        "app-7a-000103": _mk_app("app-7a-000103", "biz-000091", "sba_authorized", "equipment", _TERM1, _P1,
                                 auth="SBA-AUTH-88232", auth_date="2028-05-21"),
        "app-7a-000104": _mk_app("app-7a-000104", "biz-000092", "sba_authorized", "working_capital", 84, 100000.0,
                                 auth="SBA-AUTH-88233", auth_date="2028-04-01"),
        "app-7a-000105": _mk_app("app-7a-000105", "biz-000092", "sba_authorized", "working_capital", 84, 150000.0,
                                 auth="SBA-AUTH-88234", auth_date="2028-03-01"),
        "app-7a-000106": _mk_app("app-7a-000106", "biz-000092", "sba_authorized", "equipment", _TERM1, 150000.0,
                                 auth="SBA-AUTH-88235", auth_date="2028-02-01"),
    }

    # Loan 1: servicing, paid through May
    pay1 = _monthly_payment(_P1, _RATE1, _TERM1)
    _int1 = _P1 * _RATE1 / 100.0 / 12.0
    _prin1 = pay1 - _int1
    out1 = _P1 - _prin1
    guarantee1 = _blend_guarantee(_P1)
    gb1 = _P1 * guarantee1
    fee1 = gb1 * _guaranty_fee_pct(gb1)

    loans = {
        "loan-7a-000001": Loan(
            loan_id="loan-7a-000001", application_id="app-7a-000101", business_id="biz-000091",
            principal_usd=_P1, closing_date="2028-04-01", first_payment_date="2028-05-01",
            maturity_date="2038-04-01", interest_rate_pct=_RATE1, interest_type="variable",
            payment_amount_usd=round(pay1, 2), scheduled_payments=_TERM1, guarantee_pct=guarantee1,
            guaranteed_balance=gb1, unguaranteed_balance=_P1 - gb1, upfront_guaranty_fee_usd=fee1,
            annual_service_fee_pct=0.0, service_fee_applicable=False, service_fee_due=0.0,
            status="servicing", delinquency_days=0, next_payment_due_date="2028-06-01",
            last_payment_date="2028-05-01", unapplied_funds=0.0, disbursed_amount_usd=_P1,
            disbursement_date="2028-04-15", outstanding_principal_usd=out1),
        "loan-7a-000002": Loan(
            loan_id="loan-7a-000002", application_id="app-7a-000104", business_id="biz-000092",
            principal_usd=100000.0, closing_date="2028-03-01", first_payment_date="2028-04-01",
            maturity_date="2035-03-01", interest_rate_pct=10.0, interest_type="variable",
            payment_amount_usd=round(_monthly_payment(100000.0, 10.0, 84), 2), scheduled_payments=84,
            guarantee_pct=0.85, guaranteed_balance=85000.0, unguaranteed_balance=15000.0,
            upfront_guaranty_fee_usd=0.0, annual_service_fee_pct=0.0, service_fee_applicable=False,
            service_fee_due=0.0, status="disbursed", delinquency_days=0,
            next_payment_due_date="2028-04-01", last_payment_date=None, unapplied_funds=0.0,
            disbursed_amount_usd=100000.0, disbursement_date="2028-03-15", outstanding_principal_usd=100000.0),
        "loan-7a-000003": Loan(
            loan_id="loan-7a-000003", application_id="app-7a-000105", business_id="biz-000092",
            principal_usd=150000.0, closing_date="2028-02-01", first_payment_date="2028-03-01",
            maturity_date="2035-02-01", interest_rate_pct=9.0, interest_type="fixed",
            payment_amount_usd=0.0, scheduled_payments=84, guarantee_pct=0.85,
            guaranteed_balance=127500.0, unguaranteed_balance=22500.0, upfront_guaranty_fee_usd=0.0,
            annual_service_fee_pct=0.0, service_fee_applicable=False, service_fee_due=0.0,
            status="default", delinquency_days=92, next_payment_due_date="2028-03-01",
            last_payment_date=None, unapplied_funds=0.0, disbursed_amount_usd=150000.0,
            disbursement_date="2028-02-10", outstanding_principal_usd=150000.0),
        "loan-7a-000004": Loan(
            loan_id="loan-7a-000004", application_id="app-7a-000106", business_id="biz-000092",
            principal_usd=150000.0, closing_date="2028-01-15", first_payment_date="2028-02-15",
            maturity_date="2038-01-15", interest_rate_pct=8.0, interest_type="variable",
            payment_amount_usd=0.0, scheduled_payments=120, guarantee_pct=0.85,
            guaranteed_balance=127500.0, unguaranteed_balance=22500.0, upfront_guaranty_fee_usd=0.0,
            annual_service_fee_pct=0.0, service_fee_applicable=False, service_fee_due=0.0,
            status="guaranty_purchase_requested", delinquency_days=0, next_payment_due_date="2028-02-15",
            last_payment_date=None, unapplied_funds=0.0, disbursed_amount_usd=150000.0,
            disbursement_date="2028-01-20", outstanding_principal_usd=150000.0),
    }

    payments = {
        "pay-000001": Payment(
            payment_id="pay-000001", loan_id="loan-7a-000001", received_date="2028-05-01",
            amount_usd=round(pay1, 2), principal=round(_prin1, 2), interest=round(_int1, 2),
            late_fee=0.0, unapplied_balance=0.0, status="applied", applied_at="2028-05-01T09:00:00Z"),
    }

    loans_out1 = loans["loan-7a-000001"].outstanding_principal_usd
    def _report(rid, loan_id, month, gb, payments_sum, status="pending", due=None, filed=None):
        return ServicingReport(
            report_id=rid, loan_id=loan_id, report_month=month,
            guaranteed_balance_outstanding=round(gb, 2), borrower_payments_received=round(payments_sum, 2),
            new_guaranty_purchases_usd=0.0, status=status, due_date=due, filed_date=filed)

    reports = {
        "srv-1502-2028-05-000001": _report(
            "srv-1502-2028-05-000001", "loan-7a-000001", "2028-05",
            loans_out1 * guarantee1, 0.0, due=_due_business_day("2028-05", BUSINESS_CAL)),
        "srv-1502-2028-04-000001": _report(
            "srv-1502-2028-04-000001", "loan-7a-000001", "2028-04",
            loans_out1 * guarantee1, round(pay1, 2), status="filed",
            due=_due_business_day("2028-04", BUSINESS_CAL), filed=_due_business_day("2028-04", BUSINESS_CAL)),
        "srv-1502-2028-05-000002": _report(
            "srv-1502-2028-05-000002", "loan-7a-000002", "2028-05",
            85000.0, 0.0, due=_due_business_day("2028-05", BUSINESS_CAL)),
        "srv-1502-2028-04-000002": _report(
            "srv-1502-2028-04-000002", "loan-7a-000002", "2028-04",
            85000.0, 0.0, due=_due_business_day("2028-04", BUSINESS_CAL)),
    }

    defaults = {
        "def-000001": Default(
            default_id="def-000001", loan_id="loan-7a-000003", default_date="2028-02-20",
            reason="payment_default", demand_notice_sent_date="2028-02-21",
            liquidation_start_date="2028-03-01", liquidation_complete_date=None,
            gross_net_liquidation_proceeds_usd=None, liquidation_expenses_usd=None, status="liquidation"),
        "def-000002": Default(
            default_id="def-000002", loan_id="loan-7a-000004", default_date="2028-01-15",
            reason="payment_default", demand_notice_sent_date="2028-01-16",
            liquidation_start_date="2028-02-01", liquidation_complete_date="2028-03-05",
            gross_net_liquidation_proceeds_usd=80000.0, liquidation_expenses_usd=5000.0,
            status="liquidation_complete"),
    }

    purchases = {
        "gpur-750-000001": GuarantyPurchase(
            purchase_id="gpur-750-000001", loan_id="loan-7a-000004", default_id="def-000002",
            purchase_request_date="2028-03-10", guaranteed_amount_claimed_usd=127500.0,
            sba_review_status="submitted", sba_paid_amount_usd=None, sba_payment_date=None,
            denial_reason=None, status="requested", payment_due_window_date="2028-05-09"),
    }

    return {
        "businesses": businesses, "principals": principals, "applications": applications,
        "loans": loans, "payments": payments, "servicing_reports": reports,
        "defaults": defaults, "guaranty_purchases": purchases,
    }


_SEED = _seed_state()


class MainModel(BaseModel):
    """Top-level model holding the full 7(a) desk state."""
    current_time: str = Field(default="2028-06-01T00:00:00Z", description="Current simulated time (ISO-8601).")
    desk_profile: DeskProfile = Field(default_factory=DeskProfile, description="Lender profile.")
    reference_data: Dict[str, ReferenceTable] = Field(default_factory=_build_reference,
                                                      description="Reference tables keyed by table:code.")
    businesses: Dict[str, SmallBusiness] = Field(default_factory=lambda: dict(_SEED["businesses"]),
                                                 description="SmallBusiness records.")
    principals: Dict[str, BorrowerPrincipal] = Field(default_factory=lambda: dict(_SEED["principals"]),
                                                     description="Borrower principals.")
    applications: Dict[str, LoanApplication] = Field(default_factory=lambda: dict(_SEED["applications"]),
                                                     description="Loan applications.")
    loans: Dict[str, Loan] = Field(default_factory=lambda: dict(_SEED["loans"]), description="Loans.")
    payments: Dict[str, Payment] = Field(default_factory=lambda: dict(_SEED["payments"]), description="Payments.")
    servicing_reports: Dict[str, ServicingReport] = Field(
        default_factory=lambda: dict(_SEED["servicing_reports"]), description="Form 1502 reports.")
    defaults: Dict[str, Default] = Field(default_factory=lambda: dict(_SEED["defaults"]), description="Defaults.")
    guaranty_purchases: Dict[str, GuarantyPurchase] = Field(
        default_factory=lambda: dict(_SEED["guaranty_purchases"]), description="Guaranty purchases.")

    business_seq: int = Field(default=93, ge=0, description="Next business id number.")
    principal_seq: int = Field(default=3, ge=0, description="Next principal id number.")
    app_seq: int = Field(default=107, ge=0, description="Next application id number.")
    loan_seq: int = Field(default=5, ge=0, description="Next loan id number.")
    payment_seq: int = Field(default=2, ge=0, description="Next payment id number.")
    default_seq: int = Field(default=3, ge=0, description="Next default id number.")
    purchase_seq: int = Field(default=2, ge=0, description="Next purchase id number.")

    @staticmethod
    def validate_authoring(before: dict, after: dict, mode: str) -> None:
        """Validate domain invariants across authoring transitions."""
        def coll(name):
            return after.get(name, {})

        businesses = coll("businesses")
        principals = coll("principals")
        applications = coll("applications")
        loans = coll("loans")
        payments = coll("payments")
        reports = coll("servicing_reports")
        defaults = coll("defaults")
        purchases = coll("guaranty_purchases")

        for pid, p in principals.items():
            if p.get("business_id") not in businesses:
                raise ValueError(f"Principal {pid} references unknown business {p.get('business_id')}.")
        bid_set = set(businesses)
        for _aid, app in applications.items():
            if app.get("business_id") not in bid_set:
                raise ValueError(f"Application {_aid} references unknown business {app.get('business_id')}.")
            for pid in app.get("principal_ids", []):
                if pid not in principals:
                    raise ValueError(f"Application {_aid} references unknown principal {pid}.")
        for lid, loan in loans.items():
            if loan.get("application_id") not in applications:
                raise ValueError(f"Loan {lid} references unknown application {loan.get('application_id')}.")
            if loan.get("business_id") not in bid_set:
                raise ValueError(f"Loan {lid} references unknown business {loan.get('business_id')}.")
        for pay_id, pay in payments.items():
            if pay.get("loan_id") not in loans:
                raise ValueError(f"Payment {pay_id} references unknown loan {pay.get('loan_id')}.")
        for rid, r in reports.items():
            if r.get("loan_id") not in loans:
                raise ValueError(f"Report {rid} references unknown loan {r.get('loan_id')}.")
        for did, d in defaults.items():
            if d.get("loan_id") not in loans:
                raise ValueError(f"Default {did} references unknown loan {d.get('loan_id')}.")
        for pid, pc in purchases.items():
            if pc.get("loan_id") not in loans:
                raise ValueError(f"Purchase {pid} references unknown loan {pc.get('loan_id')}.")
            if pc.get("default_id") not in defaults:
                raise ValueError(f"Purchase {pid} references unknown default {pc.get('default_id')}.")


DATABASE_SCHEMA = [
    DeskProfile, ReferenceTable, SmallBusiness, BorrowerPrincipal, LoanApplication,
    Loan, Payment, ServicingReport, Default, GuarantyPurchase, Deadline, MainModel,
]

AUTHORING_POLICY = {
    "seed": ["/desk_profile", "/reference_data", "/businesses", "/principals", "/applications",
             "/loans", "/payments", "/servicing_reports", "/defaults", "/guaranty_purchases"],
    "advance": [],
    "protected": [
        "/businesses/*/business_id", "/principals/*/principal_id",
        "/applications/*/application_id", "/loans/*/loan_id",
        "/loans/*/guarantee_pct", "/loans/*/guaranteed_balance",
        "/loans/*/unguaranteed_balance", "/loans/*/upfront_guaranty_fee_usd",
        "/loans/*/annual_service_fee_pct",
        "/payments/*/payment_id", "/servicing_reports/*/report_id",
        "/defaults/*/default_id", "/guaranty_purchases/*/purchase_id",
    ],
    "collections": {
        "/businesses": {"key": "business_id", "counter": "/business_seq", "counter_prefix": "biz-"},
        "/principals": {"key": "principal_id", "counter": "/principal_seq", "counter_prefix": "prin-"},
        "/applications": {"key": "application_id", "counter": "/app_seq", "counter_prefix": "app-7a-"},
        "/loans": {"key": "loan_id", "counter": "/loan_seq", "counter_prefix": "loan-7a-"},
        "/payments": {"key": "payment_id", "counter": "/payment_seq", "counter_prefix": "pay-"},
        "/servicing_reports": {"key": "report_id"},
        "/defaults": {"key": "default_id", "counter": "/default_seq", "counter_prefix": "def-"},
        "/guaranty_purchases": {"key": "purchase_id", "counter": "/purchase_seq", "counter_prefix": "gpur-750-"},
    },
}


# ---------------------------------------------------------------------------
# Environment
# ---------------------------------------------------------------------------


class Sba7aDesk:
    def __init__(self, config: dict):
        self.config = MainModel(**config)

    # ---- helpers ----------------------------------------------------------
    def _today(self) -> date:
        return _parse(self.config.current_time)

    def _ref(self, table, code):
        return self.config.reference_data.get(f"{table}:{code}")

    def _set_of(self, table):
        return sorted(code for key, code in [k.split(":", 1) for k in self.config.reference_data
                                             if k.split(":", 1)[0] == table])

    def _delinquency(self, loan: Loan) -> int:
        base = loan.delinquency_days or 0
        if loan.next_payment_due_date:
            due = _parse(loan.next_payment_due_date)
            today = self._today()
            if today > due:
                overdue = (today - due).days
                return max(base, overdue)
        return base

    def _cap(self, principal: float, term: int) -> Optional[float]:
        if principal <= 25000:
            return None
        rule = self._ref("interest_cap_rules", "rule")
        attrs = rule.attributes if rule else {}
        short_months = int(attrs.get("short_term_months", 84))
        spread = int(attrs.get("short_cap_spread_bps", 225)) if term < short_months \
            else int(attrs.get("long_cap_spread_bps", 275))
        return self.config.desk_profile.prime_rate_pct + spread / 100.0

    def _loan_view(self, loan: Loan) -> dict:
        d = loan.model_dump()
        d.pop("disbursed_amount_usd", None)
        d.pop("disbursement_date", None)
        d.pop("outstanding_principal_usd", None)
        d.pop("service_fee_due", None)
        return d

    # ---- origination ------------------------------------------------------
    @tool
    def get_desk_profile(self) -> dict:
        """Load the lender profile, caps, windows, current date, and business-day calendar.

        Returns:
            The DeskProfile record.
        """
        prof = self.config.desk_profile.model_dump()
        prof["today"] = self._today().isoformat()
        return prof

    @tool
    def get_reference_data(self, table: str) -> dict:
        """Resolve a reference vocabulary table or statutory constant.

        Args:
            table: Reference table name.

        Returns:
            Dictionary with the table name and its rows.
        """
        known = sorted({k.split(":", 1)[0] for k in self.config.reference_data})
        if table not in known:
            return _err(
                "invalid_request",
                "REF_UNKNOWN_TABLE",
                f"Unknown reference table '{table}'. Valid tables: {', '.join(known)}.",
                table=table,
            )
        rows = []
        for key, ref in self.config.reference_data.items():
            if key.split(":", 1)[0] == table:
                row = ref.model_dump()
                row.pop("table", None)
                rows.append(row)
        rows.sort(key=lambda r: r.get("code", ""))
        return {"table": table, "rows": rows}

    @tool
    def list_borrowers(self, q: Optional[str] = None, eligibility_status: Optional[str] = None,
                       limit: int = 25) -> dict:
        """Discover SmallBusiness records by name/size/eligibility.

        Args:
            q: Search substring against legal_name or dba_name.
            eligibility_status: qualified/not_qualified/ineligible.
            limit: Max rows to return.

        Returns:
            Paginated list envelope.
        """
        rows = []
        for biz in self.config.businesses.values():
            if not biz.active:
                continue
            if q:
                hay = (biz.legal_name or "") + " " + (biz.dba_name or "")
                if q.lower() not in hay.lower():
                    continue
            if eligibility_status == "qualified" and not (biz.size_qualifies and biz.eligible_industry_flag):
                continue
            if eligibility_status == "not_qualified" and biz.size_qualifies:
                continue
            if eligibility_status == "ineligible" and biz.eligible_industry_flag:
                continue
            rows.append(biz)
        rows.sort(key=lambda b: b.business_id)
        data = [b.model_dump() for b in rows[:limit]]
        return {"object": "list", "data": data, "has_more": len(rows) > limit, "total_count": len(rows)}

    @tool
    def get_borrower(self, business_id: str) -> dict:
        """Read one SmallBusiness with principals and derived eligibility flags.

        Args:
            business_id: The SmallBusiness id.

        Returns:
            The SmallBusiness plus its principals.
        """
        biz = self.config.businesses.get(business_id)
        if biz is None:
            return _err("not_found", "BIZ_NOT_FOUND", f"Business {business_id} not found.", business_id=business_id)
        out = biz.model_dump()
        principals = [p for p in self.config.principals.values() if p.business_id == business_id and p.active]
        principals.sort(key=lambda p: p.principal_id)
        out["principals"] = [p.model_dump() for p in principals]
        return out

    @tool
    def create_borrower(self, legal_name: str, ein_masked: str, naics_code: str,
                        avg_annual_receipts_usd: float, employee_count: int, business_type: str,
                        located_in_us: bool = True, active: bool = True) -> dict:
        """Onboard a SmallBusiness and compute size eligibility from NAICS lookup.

        Args:
            legal_name: Legal name.
            ein_masked: Masked EIN.
            naics_code: 6-digit NAICS code.
            avg_annual_receipts_usd: 3-year average receipts.
            employee_count: Headcount.
            business_type: Legal form.
            located_in_us: Located in US.
            active: Active flag.

        Returns:
            The created borrower.
        """
        if self._ref("business_types", business_type) is None:
            return _err("validation_error", "BIZ_UNKNOWN_TYPE",
                        f"Business type '{business_type}' is not a recognized form.", business_type=business_type)
        if self._ref("ineligible_business_types", business_type) is not None:
            return _err("validation_error", "BIZ_INELIGIBLE_TYPE",
                        f"Business type '{business_type}' is ineligible for 7(a).",
                        business_type=business_type, reference="SBA SOP 50 10, Chapter 4")
        std = self._ref("size_standards", naics_code)
        if std is None:
            return _err("validation_error", "BIZ_UNKNOWN_NAICS",
                        f"No size standard for NAICS {naics_code}.", naics_code=naics_code)
        if employee_count < 0 or avg_annual_receipts_usd < 0:
            return _err("validation_error", "BIZ_NEGATIVE_VALUES", "Receipts and headcount must be non-negative.")
        attrs = std.attributes
        size_qualifies = True
        if "employee_limit" in attrs:
            size_qualifies = size_qualifies and employee_count <= int(attrs["employee_limit"])
        if "receipts_limit" in attrs:
            size_qualifies = size_qualifies and avg_annual_receipts_usd <= float(attrs["receipts_limit"])
        biz_id = f"biz-{self.config.business_seq:06d}"
        self.config.business_seq += 1
        biz = SmallBusiness(
            business_id=biz_id, legal_name=legal_name, ein_masked=ein_masked, naics_code=naics_code,
            avg_annual_receipts_usd=avg_annual_receipts_usd, employee_count=employee_count,
            business_type=business_type, located_in_us=located_in_us,
            eligible_industry_flag=True, size_standard_code=naics_code,
            size_qualifies=size_qualifies, active=active)
        self.config.businesses[biz_id] = biz
        return biz.model_dump()

    @tool
    def add_borrower_principal(self, business_id: str, full_name: str, role: str, ownership_pct: float,
                               has_form_413: bool, has_form_912: bool, personal_net_worth_usd: float) -> dict:
        """Attach an owner/guarantor and record Form 413/912 evidence.

        Args:
            business_id: The SmallBusiness id.
            full_name: Principal full name.
            role: owner or guarantor.
            ownership_pct: Ownership percentage.
            has_form_413: Form 413 on file.
            has_form_912: Form 912 on file.
            personal_net_worth_usd: Personal net worth.

        Returns:
            The created principal.
        """
        if self.config.businesses.get(business_id) is None:
            return _err("not_found", "BIZ_NOT_FOUND", f"Business {business_id} not found.", business_id=business_id)
        if role not in ("owner", "guarantor"):
            return _err("validation_error", "PRIN_INVALID_ROLE", f"Role '{role}' must be owner or guarantor.")
        if ownership_pct < 0 or ownership_pct > 100:
            return _err("validation_error", "PRIN_INVALID_OWNERSHIP", "Ownership must be 0-100.")
        if personal_net_worth_usd < 0:
            return _err("validation_error", "PRIN_NEGATIVE_NET_WORTH",
                        "personal_net_worth_usd must be non-negative.",
                        personal_net_worth_usd=personal_net_worth_usd)
        is_guarantor = role == "guarantor" or ownership_pct >= 20
        if is_guarantor and not (has_form_413 and has_form_912):
            return _err("validation_error", "PRIN_REQUIRED_FORM_MISSING",
                        "Guarantor with >=20% ownership must have Forms 413 and 912 on file.", principal_id=None)
        pid = f"prin-{self.config.principal_seq:06d}"
        self.config.principal_seq += 1
        prin = BorrowerPrincipal(
            principal_id=pid, business_id=business_id, full_name=full_name, role=role,
            ownership_pct=ownership_pct, has_form_413=has_form_413, has_form_912=has_form_912,
            is_guarantor=is_guarantor, personal_net_worth_usd=personal_net_worth_usd, active=True)
        self.config.principals[pid] = prin
        return prin.model_dump()

    @tool
    def apply_for_loan(self, business_id: str, requested_amount_usd: float, use_of_proceeds_code: str,
                       interest_type: str, term_months: int, subtype: Optional[str] = None) -> dict:
        """Create a draft LoanApplication (Form 1919 data).

        Args:
            business_id: The SmallBusiness id.
            requested_amount_usd: Requested amount.
            use_of_proceeds_code: Use of proceeds code.
            interest_type: fixed or variable.
            term_months: Requested term in months.
            subtype: Optional subtype.

        Returns:
            The draft application.
        """
        biz = self.config.businesses.get(business_id)
        if biz is None:
            return _err("not_found", "BIZ_NOT_FOUND", f"Business {business_id} not found.", business_id=business_id)
        if not biz.active:
            return _err("invalid_state", "BIZ_INACTIVE", f"Business {business_id} is inactive.", business_id=business_id)
        if self._ref("use_of_proceeds_codes", use_of_proceeds_code) is None:
            return _err("validation_error", "APP_INVALID_UOP", f"Unknown use of proceeds '{use_of_proceeds_code}'.")
        if interest_type not in ("fixed", "variable"):
            return _err("validation_error", "APP_INVALID_INTEREST", "interest_type must be fixed or variable.")
        if requested_amount_usd < 0 or term_months < 0:
            return _err("validation_error", "APP_NEGATIVE", "Amount and term must be non-negative.")
        aid = f"app-7a-{self.config.app_seq:06d}"
        self.config.app_seq += 1
        pids = sorted([p.principal_id for p in self.config.principals.values()
                       if p.business_id == business_id and p.active])
        app = LoanApplication(
            application_id=aid, business_id=business_id, principal_ids=pids, subtype=subtype,
            requested_amount_usd=requested_amount_usd, term_months=term_months,
            use_of_proceeds_code=use_of_proceeds_code, interest_type=interest_type)
        self.config.applications[aid] = app
        out = app.model_dump()
        out["credit_elsewhere_finding"] = None
        return out

    @tool
    def update_application(self, application_id: str, use_of_proceeds_code: Optional[str] = None,
                           term_months: Optional[int] = None, requested_amount_usd: Optional[float] = None,
                           credit_elsewhere_finding: Optional[str] = None, notes: Optional[str] = None) -> dict:
        """Fill or amend credit factors and set the credit_elsewhere_finding.

        Args:
            application_id: The LoanApplication id.
            use_of_proceeds_code: Use of proceeds code.
            term_months: Term in months.
            requested_amount_usd: Requested amount.
            credit_elsewhere_finding: cannot_obtain/could_obtain/waived.
            notes: Free-form notes.

        Returns:
            The updated application.
        """
        app = self.config.applications.get(application_id)
        if app is None:
            return _err("not_found", "APP_NOT_FOUND", f"Application {application_id} not found.", application_id=application_id)
        if app.status not in ("draft", "eligibility_under_review"):
            return _err("invalid_state", "APP_NOT_EDITABLE", f"Application status '{app.status}' does not allow edits.")
        if use_of_proceeds_code is not None:
            if self._ref("use_of_proceeds_codes", use_of_proceeds_code) is None:
                return _err("validation_error", "APP_INVALID_UOP", f"Unknown use of proceeds '{use_of_proceeds_code}'.")
            app.use_of_proceeds_code = use_of_proceeds_code
        if term_months is not None:
            if term_months < 0:
                return _err("validation_error", "APP_NEGATIVE", "Term must be non-negative.")
            app.term_months = term_months
        if requested_amount_usd is not None:
            if requested_amount_usd < 0:
                return _err("validation_error", "APP_NEGATIVE", "Amount must be non-negative.")
            app.requested_amount_usd = requested_amount_usd
        if credit_elsewhere_finding is not None:
            if credit_elsewhere_finding not in ("cannot_obtain", "could_obtain", "waived"):
                return _err("validation_error", "APP_INVALID_CE", "credit_elsewhere_finding must be cannot_obtain/could_obtain/waived.")
            app.credit_elsewhere_finding = credit_elsewhere_finding
        if notes is not None:
            app.notes = notes
        return {"application_id": app.application_id, "use_of_proceeds_code": app.use_of_proceeds_code,
                "term_months": app.term_months, "requested_amount_usd": app.requested_amount_usd,
                "credit_elsewhere_finding": app.credit_elsewhere_finding, "notes": app.notes, "status": app.status}

    @tool
    def check_eligibility(self, application_id: str) -> dict:
        """Compute size, business-type, and use-of-proceeds eligibility (read-only, no state change).

        Args:
            application_id: The LoanApplication id.

        Returns:
            The application with per-factor determinations and all_factors_pass.
        """
        app = self.config.applications.get(application_id)
        if app is None:
            return _err("not_found", "APP_NOT_FOUND", f"Application {application_id} not found.", application_id=application_id)
        if app.status not in ("draft", "eligibility_under_review"):
            return _err("invalid_state", "APP_NOT_REVIEWABLE",
                        f"Application must be in 'draft' or 'eligibility_under_review' to check eligibility, status is '{app.status}'.")
        biz = self.config.businesses.get(app.business_id)
        size_ok = bool(biz is not None and biz.size_qualifies)
        type_ok = (biz is not None
                   and self._ref("business_types", biz.business_type) is not None
                   and self._ref("ineligible_business_types", biz.business_type) is None)
        uop_ok = self._ref("use_of_proceeds_codes", app.use_of_proceeds_code) is not None
        ce_ok = app.credit_elsewhere_finding in ("cannot_obtain", "waived")

        failed = []
        if not size_ok:
            failed.append("size_qualifies")
        if not type_ok:
            failed.append("business_type_eligible")
        if not uop_ok:
            failed.append("use_of_proceeds_eligible")
        if not ce_ok:
            failed.append("credit_elsewhere_finding")

        if failed:
            detail = {}
            if "business_type_eligible" in failed:
                detail = {"business_type": biz.business_type if biz else None,
                          "reference": "SBA SOP 50 10, Chapter 4"}
            return _err("eligibility_failure", "ELIG_INELIGIBLE_BUSINESS_TYPE",
                        "The applicant is not fully eligible for 7(a).", application_id=application_id,
                        failed_factors=failed, detail=detail)

        return {"application_id": app.application_id, "status": app.status,
                "size_qualifies": size_ok, "business_type_eligible": type_ok,
                "use_of_proceeds_eligible": uop_ok,
                "credit_elsewhere_finding": app.credit_elsewhere_finding, "all_factors_pass": True}

    @tool
    def submit_application_to_sba(self, application_id: str, submitted_at: str) -> dict:
        """Send an eligible application to the SBA for authorization after a genuine passing eligibility check.

        Args:
            application_id: The LoanApplication id.
            submitted_at: ISO-8601 submission timestamp.

        Returns:
            The submitted application.
        """
        app = self.config.applications.get(application_id)
        if app is None:
            return _err("not_found", "APP_NOT_FOUND", f"Application {application_id} not found.", application_id=application_id)
        if app.status not in ("draft", "eligibility_under_review"):
            return _err("invalid_state", "APP_NOT_REVIEWED",
                        "Application must be in 'draft' or 'eligibility_under_review' before SBA submission.")
        if _strict_date(submitted_at) is None:
            return _err("validation_error", "APP_INVALID_SUBMITTED_AT",
                        f"Invalid submitted_at '{submitted_at}'; expected a valid ISO-8601 timestamp.",
                        submitted_at=submitted_at)
        biz = self.config.businesses.get(app.business_id)
        size_ok = bool(biz is not None and biz.size_qualifies)
        type_ok = (biz is not None
                   and self._ref("business_types", biz.business_type) is not None
                   and self._ref("ineligible_business_types", biz.business_type) is None)
        uop_ok = self._ref("use_of_proceeds_codes", app.use_of_proceeds_code) is not None
        ce_ok = app.credit_elsewhere_finding in ("cannot_obtain", "waived")
        failed = []
        if not size_ok:
            failed.append("size_qualifies")
        if not type_ok:
            failed.append("business_type_eligible")
        if not uop_ok:
            failed.append("use_of_proceeds_eligible")
        if not ce_ok:
            failed.append("credit_elsewhere_finding")
        if failed:
            return _err("eligibility_failure", "ELIG_INELIGIBLE_BUSINESS_TYPE",
                        "The applicant is not fully eligible for 7(a).", application_id=application_id,
                        failed_factors=failed)
        app.status = "submitted_to_sba"
        app.submitted_at = submitted_at
        return {"application_id": app.application_id, "status": app.status, "submitted_at": app.submitted_at}

    @tool
    def receive_sba_authorization(self, application_id: str, sba_authorization_number: str,
                                  sba_authorization_date: str) -> dict:
        """Post an inbound SBA authorization record.

        Args:
            application_id: The LoanApplication id.
            sba_authorization_number: SBA authorization number.
            sba_authorization_date: ISO-8601 authorization date.

        Returns:
            The authorized application.
        """
        app = self.config.applications.get(application_id)
        if app is None:
            return _err("not_found", "APP_NOT_FOUND", f"Application {application_id} not found.", application_id=application_id)
        if app.status != "submitted_to_sba":
            return _err("invalid_state", "APP_NOT_SUBMITTED",
                        "Application must be submitted_to_sba to receive authorization.")
        if _strict_date(sba_authorization_date) is None:
            return _err("validation_error", "APP_INVALID_AUTH_DATE",
                        f"Invalid sba_authorization_date '{sba_authorization_date}'; expected a valid ISO-8601 date.",
                        sba_authorization_date=sba_authorization_date)
        app.status = "sba_authorized"
        app.sba_authorization_number = sba_authorization_number
        app.sba_authorization_date = sba_authorization_date
        return {"application_id": app.application_id, "status": app.status,
                "sba_authorization_number": sba_authorization_number,
                "sba_authorization_date": sba_authorization_date}

    @tool
    def decline_application(self, application_id: str, reason: str) -> dict:
        """Terminate an application at origination for internal or SBA decline.

        Args:
            application_id: The LoanApplication id.
            reason: Decline reason.

        Returns:
            The declined application.
        """
        app = self.config.applications.get(application_id)
        if app is None:
            return _err("not_found", "APP_NOT_FOUND", f"Application {application_id} not found.", application_id=application_id)
        if app.status in ("declined", "withdrawn"):
            return _err("invalid_state", "APP_TERMINAL", f"Application already in terminal state '{app.status}'.")
        app.status = "declined"
        app.decline_reason = reason
        return {"application_id": app.application_id, "status": app.status, "decline_reason": reason}

    @tool
    def withdraw_application(self, application_id: str, reason: str) -> dict:
        """Process an applicant's withdrawal of the application.

        Args:
            application_id: The LoanApplication id.
            reason: Withdrawal reason.

        Returns:
            The withdrawn application.
        """
        app = self.config.applications.get(application_id)
        if app is None:
            return _err("not_found", "APP_NOT_FOUND", f"Application {application_id} not found.", application_id=application_id)
        if app.status in ("declined", "withdrawn"):
            return _err("invalid_state", "APP_TERMINAL", f"Application already in terminal state '{app.status}'.")
        if app.status == "sba_authorized":
            return _err("invalid_state", "APP_TERMINAL", "Application already in terminal state 'sba_authorized'.")
        app.status = "withdrawn"
        return {"application_id": app.application_id, "status": app.status, "decline_reason": None}

    # ---- closing & servicing ----------------------------------------------
    @tool
    def close_loan(self, application_id: str, principal_usd: float, closing_date: str,
                   first_payment_date: str, interest_rate_pct: float, maturity_date: Optional[str] = None) -> dict:
        """Turn an SBA-authorized application into a Loan with capped pricing and guaranty math.

        Args:
            application_id: The LoanApplication id (must be sba_authorized).
            principal_usd: Final principal amount.
            closing_date: ISO-8601 closing date.
            first_payment_date: ISO-8601 first payment due date.
            interest_rate_pct: Capped rate to close at.
            maturity_date: Optional ISO-8601 maturity; derived from term if absent.

        Returns:
            The created loan.
        """
        app = self.config.applications.get(application_id)
        if app is None:
            return _err("not_found", "APP_NOT_FOUND", f"Application {application_id} not found.", application_id=application_id)
        if app.status != "sba_authorized":
            return _err("invalid_state", "APP_NOT_AUTHORIZED",
                        "Application must be sba_authorized before closing.")
        if principal_usd < 0 or interest_rate_pct < 0:
            return _err("pricing_error", "PRICE_NEGATIVE", "Principal and rate must be non-negative.")
        if _strict_date(closing_date) is None:
            return _err("validation_error", "PRICE_INVALID_CLOSING_DATE",
                        f"Invalid closing_date '{closing_date}'; expected a valid ISO-8601 date.",
                        closing_date=closing_date)
        if _strict_date(first_payment_date) is None:
            return _err("validation_error", "PRICE_INVALID_FIRST_PAYMENT_DATE",
                        f"Invalid first_payment_date '{first_payment_date}'; expected a valid ISO-8601 date.",
                        first_payment_date=first_payment_date)
        if maturity_date is not None and _strict_date(maturity_date) is None:
            return _err("validation_error", "PRICE_INVALID_MATURITY_DATE",
                        f"Invalid maturity_date '{maturity_date}'; expected a valid ISO-8601 date.",
                        maturity_date=maturity_date)
        term = app.term_months
        win = self._ref("maturity_windows", app.use_of_proceeds_code)
        max_term = int(win.attributes.get("max_term_months", 0)) if win else 0
        if max_term and term > max_term:
            return _err("pricing_error", "PRICE_TERM_BEYOND_WINDOW",
                        f"Term {term} months exceeds the {max_term}-month window for {app.use_of_proceeds_code}.",
                        use_of_proceeds_code=app.use_of_proceeds_code)
        cap = self._cap(principal_usd, term)
        if cap is not None and interest_rate_pct > cap + 1e-9:
            years = "under 7-year" if term < 84 else "7-year or longer"
            return _err("pricing_error", "PRICE_RATE_ABOVE_CAP",
                        f"Interest rate {interest_rate_pct:.2f}% exceeds the SOP cap of {cap:.2f}% for a {years} loan.",
                        reference="SBA SOP 50 10, Chapter on lending")
        cl = _parse(closing_date)
        computed = _add_months(cl, term)
        if maturity_date is not None and _parse(maturity_date) != computed:
            return _err("pricing_error", "PRICE_MATURITY_MISMATCH",
                        f"Maturity {maturity_date} does not match closing + {term} months ({computed.isoformat()}).")
        mat = maturity_date if maturity_date is not None else computed.isoformat()

        guarantee = _blend_guarantee(principal_usd)
        gb = principal_usd * guarantee
        ugb = principal_usd - gb
        fee = gb * _guaranty_fee_pct(gb)
        service_applicable = gb > 1000000
        service_pct = 0.50 if service_applicable else 0.0
        service_due = gb * service_pct / 100.0 / 12.0 if service_applicable else 0.0
        payment = _monthly_payment(principal_usd, interest_rate_pct, term)

        lid = f"loan-7a-{self.config.loan_seq:06d}"
        self.config.loan_seq += 1
        loan = Loan(
            loan_id=lid, application_id=application_id, business_id=app.business_id,
            principal_usd=principal_usd, closing_date=closing_date, first_payment_date=first_payment_date,
            maturity_date=mat, interest_rate_pct=interest_rate_pct, interest_type=app.interest_type,
            payment_amount_usd=round(payment, 2), scheduled_payments=term, guarantee_pct=round(guarantee, 6),
            guaranteed_balance=round(gb, 2), unguaranteed_balance=round(ugb, 2),
            upfront_guaranty_fee_usd=round(fee, 2), annual_service_fee_pct=service_pct,
            service_fee_applicable=service_applicable, service_fee_due=round(service_due, 2),
            status="closed", next_payment_due_date=first_payment_date,
            outstanding_principal_usd=principal_usd)
        self.config.loans[lid] = loan
        out = self._loan_view(loan)
        out["service_fee_applicable"] = loan.service_fee_applicable
        return out

    @tool
    def disburse_loan(self, loan_id: str, disbursed_amount_usd: float, disbursement_date: str) -> dict:
        """Record loan disbursement, moving the loan from closed to disbursed.

        Args:
            loan_id: The Loan id.
            disbursed_amount_usd: Amount disbursed (must not exceed principal).
            disbursement_date: ISO-8601 disbursement date.

        Returns:
            The updated loan.
        """
        loan = self.config.loans.get(loan_id)
        if loan is None:
            return _err("not_found", "LOAN_NOT_FOUND", f"Loan {loan_id} not found.", loan_id=loan_id)
        if loan.status != "closed":
            return _err("invalid_state", "LOAN_NOT_CLOSED", "Loan must be 'closed' before disbursement.")
        if disbursed_amount_usd <= 0 or disbursed_amount_usd > loan.principal_usd + 1e-9:
            return _err("invalid_state", "LOAN_DISBURSEMENT_INVALID",
                        f"Disbursed amount must be between 0 and principal {loan.principal_usd}.")
        if _strict_date(disbursement_date) is None:
            return _err("validation_error", "LOAN_INVALID_DISBURSEMENT_DATE",
                        f"Invalid disbursement_date '{disbursement_date}'; expected a valid ISO-8601 date.",
                        disbursement_date=disbursement_date)
        loan.status = "disbursed"
        loan.disbursed_amount_usd = disbursed_amount_usd
        loan.disbursement_date = disbursement_date
        return {"loan_id": loan.loan_id, "status": loan.status, "principal_usd": loan.principal_usd,
                "disbursed_amount_usd": disbursed_amount_usd, "disbursement_date": disbursement_date,
                "next_payment_due_date": loan.next_payment_due_date}

    @tool
    def record_payment(self, loan_id: str, received_date: str, amount_usd: float, late_fee: float = 0.0) -> dict:
        """Receive and apply a borrower payment to interest, principal, and fees.

        Args:
            loan_id: The Loan id.
            received_date: ISO-8601 date funds received.
            amount_usd: Total remitted amount.
            late_fee: Late fee to charge and collect.

        Returns:
            The payment and the updated loan.
        """
        loan = self.config.loans.get(loan_id)
        if loan is None:
            return _err("not_found", "LOAN_NOT_FOUND", f"Loan {loan_id} not found.", loan_id=loan_id)
        if loan.status not in ("servicing", "disbursed"):
            return _err("invalid_state", "LOAN_INACTIVE_PAYMENT",
                        f"Loan status '{loan.status}' does not accept borrower payments.")
        if amount_usd < 0 or late_fee < 0:
            return _err("validation_error", "PAY_NEGATIVE", "Payment amount and late fee must be non-negative.")
        if late_fee > amount_usd + 1e-9:
            return _err("validation_error", "PAY_INSUFFICIENT", "Payment amount must cover the late fee.")
        if _strict_date(received_date) is None:
            return _err("validation_error", "PAY_INVALID_RECEIVED_DATE",
                        f"Invalid received_date '{received_date}'; expected a valid ISO-8601 date.",
                        received_date=received_date)
        old_next = loan.next_payment_due_date
        late, interest, principal, unapplied = _split_payment(
            loan.outstanding_principal_usd, loan.interest_rate_pct, amount_usd, late_fee)
        loan.outstanding_principal_usd = max(0.0, loan.outstanding_principal_usd - principal)
        loan.unapplied_funds += unapplied
        loan.last_payment_date = received_date
        loan.status = "servicing" if loan.status == "disbursed" else loan.status
        new_next = _add_months(_parse(old_next), 1).isoformat()
        loan.next_payment_due_date = new_next
        today = self._today()
        due = _parse(new_next)
        loan.delinquency_days = max(0, (today - due).days) if today > due else 0
        if loan.outstanding_principal_usd <= 0.01:
            loan.status = "paid_in_full"

        pay_id = f"pay-{self.config.payment_seq:06d}"
        self.config.payment_seq += 1
        applied_at = f"{received_date}T09:00:00Z"
        payment = Payment(
            payment_id=pay_id, loan_id=loan_id, received_date=received_date, amount_usd=amount_usd,
            principal=round(principal, 2), interest=round(interest, 2), late_fee=round(late, 2),
            unapplied_balance=round(unapplied, 2), status="applied", applied_at=applied_at)
        self.config.payments[pay_id] = payment

        return {"payment_id": payment.payment_id, "loan_id": loan_id, "received_date": received_date,
                "amount_usd": amount_usd, "principal": round(principal, 2), "interest": round(interest, 2),
                "late_fee": round(late, 2), "unapplied_balance": round(unapplied, 2),
                "status": payment.status, "applied_at": applied_at, "loan": {
                    "loan_id": loan_id, "status": loan.status,
                    "next_payment_due_date": loan.next_payment_due_date,
                    "delinquency_days": loan.delinquency_days, "last_payment_date": loan.last_payment_date}}

    @tool
    def compute_payment_schedule(self, principal_usd: float, interest_rate_pct: float, term_months: int,
                                 closing_date: str) -> dict:
        """Dry-run the amortized level payment and term.

        Args:
            principal_usd: Principal.
            interest_rate_pct: Annual rate in percent.
            term_months: Term in months.
            closing_date: ISO-8601 closing date.

        Returns:
            The schedule and total interest.
        """
        if principal_usd < 0 or interest_rate_pct < 0 or term_months < 0:
            return _err("validation_error", "SCHED_NEGATIVE", "Principal, rate, and term must be non-negative.")
        if _strict_date(closing_date) is None:
            return _err("validation_error", "SCHED_INVALID_CLOSING_DATE",
                        f"Invalid closing_date '{closing_date}'; expected a valid ISO-8601 date.",
                        closing_date=closing_date)
        payment = _monthly_payment(principal_usd, interest_rate_pct, term_months)
        total = payment * term_months
        interest = total - principal_usd
        mat = _add_months(_parse(closing_date), term_months).isoformat()
        return {"principal_usd": principal_usd, "interest_rate_pct": interest_rate_pct,
                "term_months": term_months, "payment_amount_usd": round(payment, 2),
                "total_interest_usd": round(interest, 2), "maturity_date": mat}

    @tool
    def generate_servicing_report(self, loan_id: str, report_month: str) -> dict:
        """Draft the monthly Form 1502 for a loan and month.

        Args:
            loan_id: The Loan id.
            report_month: YYYY-MM report period.

        Returns:
            The pending servicing report.
        """
        loan = self.config.loans.get(loan_id)
        if loan is None:
            return _err("not_found", "LOAN_NOT_FOUND", f"Loan {loan_id} not found.", loan_id=loan_id)
        if loan.status not in ("servicing", "disbursed", "default", "liquidation",
                               "guaranty_purchase_requested", "guaranty_paid"):
            return _err("invalid_state", "SRV_LOAN_NOT_SERVICING",
                        "Loan must be in 'servicing' or later to generate a report.")
        if len(report_month) != 7 or report_month[4] != "-" or _strict_date(report_month + "-01") is None:
            return _err("validation_error", "SRV_INVALID_MONTH",
                        f"Invalid report_month '{report_month}'; expected YYYY-MM.", report_month=report_month)
        existing = [r for r in self.config.servicing_reports.values()
                    if r.loan_id == loan_id and r.report_month == report_month]
        if existing:
            return _err("duplicate", "SRV_REPORT_EXISTS",
                        f"Servicing report for {report_month} already exists for this loan.")
        month_payments = sum(p.amount_usd for p in self.config.payments.values()
                             if p.loan_id == loan_id and p.received_date.startswith(report_month))
        gb = loan.outstanding_principal_usd * loan.guarantee_pct
        rid = f"srv-1502-{report_month}-{loan_id.rsplit('-', 1)[-1]}"
        due = _due_business_day(report_month, self.config.desk_profile.business_day_calendar)
        srv_fee = round(gb * loan.annual_service_fee_pct / 100.0 / 12.0, 2) if loan.service_fee_applicable else 0.0
        report = ServicingReport(
            report_id=rid, loan_id=loan_id, report_month=report_month,
            guaranteed_balance_outstanding=round(gb, 2), borrower_payments_received=round(month_payments, 2),
            new_guaranty_purchases_usd=0.0, service_fee_usd=srv_fee, due_date=due)
        self.config.servicing_reports[rid] = report
        return report.model_dump()

    @tool
    def file_servicing_report(self, report_id: str) -> dict:
        """Mark a pending Form 1502 as filed.

        Args:
            report_id: The ServicingReport id.

        Returns:
            The filed report.
        """
        report = self.config.servicing_reports.get(report_id)
        if report is None:
            return _err("not_found", "SRV_NOT_FOUND", f"Report {report_id} not found.", report_id=report_id)
        if report.status != "pending":
            return _err("invalid_state", "SRV_NOT_PENDING", f"Report already in state '{report.status}'.")
        report.status = "filed"
        report.filed_date = self._today().isoformat()
        return {"report_id": report.report_id, "loan_id": report.loan_id, "report_month": report.report_month,
                "status": report.status, "due_date": report.due_date, "filed_date": report.filed_date,
                "service_fee_usd": report.service_fee_usd}

    @tool
    def list_servicing_reports(self, loan_id: Optional[str] = None, status: Optional[str] = None,
                               due_before: Optional[str] = None, limit: int = 25) -> dict:
        """List Form 1502 reports filtered by loan, status, or due window.

        Args:
            loan_id: Filter by loan.
            status: Filter by status.
            due_before: Only reports with due_date <= this ISO date.
            limit: Max rows.

        Returns:
            Paginated list envelope.
        """
        rows = []
        for r in self.config.servicing_reports.values():
            if loan_id and r.loan_id != loan_id:
                continue
            if status and r.status != status:
                continue
            if due_before and r.due_date > due_before:
                continue
            rows.append(r)
        rows.sort(key=lambda r: (r.report_month, r.loan_id))
        data = [r.model_dump() for r in rows[:limit]]
        return {"object": "list", "data": data, "has_more": len(rows) > limit, "total_count": len(rows)}

    # ---- default & recovery ------------------------------------------------
    @tool
    def open_default(self, loan_id: str, reason: str, default_date: str, demand_notice_sent_date: str) -> dict:
        """Open a default on a delinquent loan and send the demand notice.

        Args:
            loan_id: The Loan id.
            reason: Default reason.
            default_date: ISO-8601 default date.
            demand_notice_sent_date: ISO-8601 demand notice date.

        Returns:
            The created default.
        """
        loan = self.config.loans.get(loan_id)
        if loan is None:
            return _err("not_found", "LOAN_NOT_FOUND", f"Loan {loan_id} not found.", loan_id=loan_id)
        if loan.status not in ("servicing", "disbursed"):
            return _err("invalid_state", "LOAN_NOT_DEFAULTABLE",
                        f"Loan status '{loan.status}' cannot be placed in default.")
        if self._ref("default_reasons", reason) is None:
            return _err("validation_error", "DEF_INVALID_REASON", f"Unknown default reason '{reason}'.")
        if _strict_date(default_date) is None:
            return _err("validation_error", "DEF_INVALID_DEFAULT_DATE",
                        f"Invalid default_date '{default_date}'; expected a valid ISO-8601 date.",
                        default_date=default_date)
        if _strict_date(demand_notice_sent_date) is None:
            return _err("validation_error", "DEF_INVALID_DEMAND_DATE",
                        f"Invalid demand_notice_sent_date '{demand_notice_sent_date}'; expected a valid ISO-8601 date.",
                        demand_notice_sent_date=demand_notice_sent_date)
        delinq = self._delinquency(loan)
        if delinq <= 0:
            return _err("invalid_state", "LOAN_NOT_DELINQUENT", "Loan is not delinquent; cannot open default.",
                        loan_id=loan_id, delinquency_days=delinq)
        did = f"def-{self.config.default_seq:06d}"
        self.config.default_seq += 1
        default = Default(default_id=did, loan_id=loan_id, default_date=default_date, reason=reason,
                          demand_notice_sent_date=demand_notice_sent_date)
        self.config.defaults[did] = default
        loan.status = "default"
        return {"default_id": default.default_id, "loan_id": loan_id, "default_date": default_date,
                "reason": reason, "demand_notice_sent_date": demand_notice_sent_date,
                "liquidation_start_date": None, "liquidation_complete_date": None,
                "gross_net_liquidation_proceeds_usd": None, "liquidation_expenses_usd": None,
                "status": default.status, "loan_status": loan.status}

    @tool
    def complete_liquidation(self, default_id: str, liquidation_complete_date: str,
                             gross_net_liquidation_proceeds_usd: float, liquidation_expenses_usd: float) -> dict:
        """Record liquidation completion and net proceeds.

        Args:
            default_id: The Default id.
            liquidation_complete_date: ISO-8601 completion date.
            gross_net_liquidation_proceeds_usd: Net proceeds.
            liquidation_expenses_usd: Liquidation expenses.

        Returns:
            The updated default.
        """
        default = self.config.defaults.get(default_id)
        if default is None:
            return _err("not_found", "DEF_NOT_FOUND", f"Default {default_id} not found.", default_id=default_id)
        if default.status == "liquidation_complete":
            return _err("invalid_state", "DEF_ALREADY_COMPLETE", "Default already liquidation_complete.")
        if _strict_date(liquidation_complete_date) is None:
            return _err("validation_error", "DEF_INVALID_LIQUIDATION_DATE",
                        f"Invalid liquidation_complete_date '{liquidation_complete_date}'; expected a valid ISO-8601 date.",
                        liquidation_complete_date=liquidation_complete_date)
        loan = self.config.loans.get(default.loan_id)
        default.status = "liquidation_complete"
        default.liquidation_complete_date = liquidation_complete_date
        default.gross_net_liquidation_proceeds_usd = gross_net_liquidation_proceeds_usd
        default.liquidation_expenses_usd = liquidation_expenses_usd
        if loan is not None and loan.status not in ("guaranty_purchase_requested", "guaranty_paid"):
            loan.status = "liquidation"
        return {"default_id": default.default_id, "loan_id": default.loan_id, "status": default.status,
                "liquidation_complete_date": liquidation_complete_date,
                "gross_net_liquidation_proceeds_usd": gross_net_liquidation_proceeds_usd,
                "liquidation_expenses_usd": liquidation_expenses_usd,
                "loan_status": loan.status if loan else None}

    @tool
    def request_guaranty_purchase(self, default_id: str, purchase_request_date: str) -> dict:
        """File the Form 750 after liquidation, claiming the guaranteed balance.

        Args:
            default_id: The Default id.
            purchase_request_date: ISO-8601 Form 750 filing date.

        Returns:
            The created guaranty purchase.
        """
        default = self.config.defaults.get(default_id)
        if default is None:
            return _err("not_found", "DEF_NOT_FOUND", f"Default {default_id} not found.", default_id=default_id)
        if default.status != "liquidation_complete":
            return _err("invalid_state", "DEF_LIQUIDATION_INCOMPLETE",
                        "Liquidation must be complete before guaranty purchase request.", default_id=default_id)
        loan = self.config.loans.get(default.loan_id)
        if loan is None or loan.status != "liquidation":
            return _err("invalid_state", "LOAN_NOT_LIQUIDATION",
                        "Loan must be in 'liquidation' to request a guaranty purchase.")
        if _strict_date(purchase_request_date) is None:
            return _err("validation_error", "PUR_INVALID_REQUEST_DATE",
                        f"Invalid purchase_request_date '{purchase_request_date}'; expected a valid ISO-8601 date.",
                        purchase_request_date=purchase_request_date)
        pid = f"gpur-750-{self.config.purchase_seq:06d}"
        self.config.purchase_seq += 1
        window = _add_days(purchase_request_date, self.config.desk_profile.guaranty_purchase_payment_days)
        purchase = GuarantyPurchase(
            purchase_id=pid, loan_id=loan.loan_id, default_id=default_id,
            purchase_request_date=purchase_request_date,
            guaranteed_amount_claimed_usd=round(loan.guaranteed_balance, 2),
            payment_due_window_date=window)
        self.config.guaranty_purchases[pid] = purchase
        loan.status = "guaranty_purchase_requested"
        return {"purchase_id": purchase.purchase_id, "loan_id": loan.loan_id, "default_id": default_id,
                "purchase_request_date": purchase_request_date,
                "guaranteed_amount_claimed_usd": purchase.guaranteed_amount_claimed_usd,
                "sba_review_status": purchase.sba_review_status, "sba_paid_amount_usd": None,
                "sba_payment_date": None, "payment_due_window_date": window,
                "status": purchase.status, "loan_status": loan.status}

    @tool
    def record_guaranty_payment(self, purchase_id: str, sba_paid_amount_usd: float, sba_payment_date: str) -> dict:
        """Post the inbound SBA guaranty payment, moving the loan to terminal guaranty_paid.

        Args:
            purchase_id: The GuarantyPurchase id.
            sba_paid_amount_usd: Amount SBA paid.
            sba_payment_date: ISO-8601 SBA payment date.

        Returns:
            The purchase with loan status.
        """
        purchase = self.config.guaranty_purchases.get(purchase_id)
        if purchase is None:
            return _err("not_found", "PUR_NOT_FOUND", f"Purchase {purchase_id} not found.", purchase_id=purchase_id)
        if purchase.status not in ("requested", "approved"):
            return _err("invalid_state", "PUR_NOT_REQUESTED", "Purchase not in a payable state.",
                        purchase_id=purchase_id)
        if sba_paid_amount_usd < 0:
            return _err("validation_error", "PUR_NEGATIVE", "SBA paid amount must be non-negative.")
        if _strict_date(sba_payment_date) is None:
            return _err("validation_error", "PUR_INVALID_PAYMENT_DATE",
                        f"Invalid sba_payment_date '{sba_payment_date}'; expected a valid ISO-8601 date.",
                        sba_payment_date=sba_payment_date)
        purchase.sba_review_status = "paid"
        purchase.sba_paid_amount_usd = sba_paid_amount_usd
        purchase.sba_payment_date = sba_payment_date
        purchase.status = "paid"
        loan = self.config.loans.get(purchase.loan_id)
        if loan is not None:
            loan.status = "guaranty_paid"
        return {"purchase_id": purchase.purchase_id, "loan_id": purchase.loan_id,
                "default_id": purchase.default_id, "purchase_request_date": purchase.purchase_request_date,
                "guaranteed_amount_claimed_usd": purchase.guaranteed_amount_claimed_usd,
                "sba_review_status": purchase.sba_review_status,
                "sba_paid_amount_usd": sba_paid_amount_usd, "sba_payment_date": sba_payment_date,
                "payment_due_window_date": purchase.payment_due_window_date,
                "loan_status": loan.status if loan else None}

    @tool
    def list_deadlines(self, category: Optional[str] = None, subject_type: Optional[str] = None,
                       loan_id: Optional[str] = None, horizon_days: Optional[int] = None,
                       include_overdue: bool = True) -> dict:
        """Derived inventory of dated obligations computed against today.

        Args:
            category: Filter by deadline category.
            subject_type: Filter by subject type.
            loan_id: Filter by loan.
            horizon_days: Only within this many days.
            include_overdue: Include overdue deadlines.

        Returns:
            Sorted list envelope of deadlines.
        """
        today = self._today()
        categories = {"payment_due", "servicing_report_filing", "liquidation_action",
                      "guaranty_purchase_payment", "first_payment_due"}
        if category and category not in categories:
            return _err("invalid_request", "DL_INVALID_CATEGORY", f"Unknown category '{category}'.")
        rows = []
        for loan in self.config.loans.values():
            if loan_id and loan.loan_id != loan_id:
                continue
            if loan.status in ("closed",) and loan.first_payment_date:
                rows.append(("first_payment_due", "loan", loan.loan_id, loan.closing_date or today.isoformat(),
                             loan.first_payment_date, "First payment due"))
            if loan.status in ("disbursed", "servicing") and loan.next_payment_due_date:
                rows.append(("payment_due", "loan", loan.loan_id, loan.closing_date or today.isoformat(),
                             loan.next_payment_due_date, "Delinquency accrual"))
        for r in self.config.servicing_reports.values():
            if loan_id and r.loan_id != loan_id:
                continue
            is_late_filed = (r.status == "filed" and r.filed_date
                             and _parse(r.filed_date) > _parse(r.due_date))
            if r.status == "pending" or is_late_filed:
                rows.append(("servicing_report_filing", "servicing_report", r.report_id, today.isoformat(),
                             r.due_date, "Late filing compliance violation"))
        for d in self.config.defaults.values():
            if loan_id and d.loan_id != loan_id:
                continue
            if d.status in ("noticed", "liquidation"):
                basis = d.liquidation_start_date or d.default_date
                due = _add_months(_parse(basis), 3)
                rows.append(("liquidation_action", "default", d.default_id, basis, due.isoformat(),
                             "Liquidation must begin/complete"))
        for p in self.config.guaranty_purchases.values():
            if loan_id and p.loan_id != loan_id:
                continue
            if p.status in ("requested", "approved") and p.payment_due_window_date:
                rows.append(("guaranty_purchase_payment", "guaranty_purchase", p.purchase_id,
                             p.purchase_request_date, p.payment_due_window_date,
                             "SBA guaranty payment window"))
        deadlines = []
        for cat, stype, subj, basis, due, cons in rows:
            if category and cat != category:
                continue
            if subject_type and stype != subject_type:
                continue
            days = (_parse(due) - today).days
            if not include_overdue and days < 0:
                continue
            if horizon_days is not None and days > horizon_days:
                continue
            status = "open" if days >= 0 else "overdue"
            deadlines.append({
                "deadline_id": f"dl-{cat}-{subj}-{due}",
                "category": cat, "subject_type": stype, "subject_id": subj,
                "basis_date": basis, "due_date": due, "days_remaining": days,
                "status": status, "consequence": cons,
            })
        deadlines.sort(key=lambda x: (x["category"], x["due_date"], x["subject_id"]))
        return {"object": "list", "data": deadlines, "has_more": False, "total_count": len(deadlines)}

    @tool
    def check_compliance(self, as_of_date: str, loan_id: Optional[str] = None) -> dict:
        """Sweep for compliance violations as of a date.

        Args:
            as_of_date: ISO-8601 date to evaluate as of.
            loan_id: Optional loan filter.

        Returns:
            A compliance report with violations and citations.
        """
        asof = _strict_date(as_of_date)
        if asof is None:
            return _err("validation_error", "COMP_INVALID_DATE",
                        f"Invalid as_of_date '{as_of_date}'; expected a valid ISO-8601 date.",
                        as_of_date=as_of_date)
        today = self._today()
        violations = []

        # late / unfiled past-due or late-filed servicing reports
        for r in self.config.servicing_reports.values():
            if loan_id and r.loan_id != loan_id:
                continue
            is_late_filed = (r.status == "filed" and r.filed_date
                             and _parse(r.filed_date) > _parse(r.due_date))
            if (r.status == "pending" and _parse(r.due_date) < asof) or is_late_filed:
                violations.append({
                    "type": "late_servicing_report", "severity": "violation",
                    "loan_id": r.loan_id, "report_id": r.report_id,
                    "due_date": r.due_date,
                    "citation": "SBA SOP 50 10, Form 1502 filing requirement"})

        # missed payments on active loans
        for loan in self.config.loans.values():
            if loan_id and loan.loan_id != loan_id:
                continue
            if loan.status in ("disbursed", "servicing") and loan.next_payment_due_date:
                if _parse(loan.next_payment_due_date) < asof:
                    violations.append({
                        "type": "missed_payment", "severity": "violation",
                        "loan_id": loan.loan_id, "due_date": loan.next_payment_due_date,
                        "delinquency_days": self._delinquency(loan),
                        "citation": "SBA SOP 50 10, delinquency management"})
            # pricing cap breach
            cap = self._cap(loan.principal_usd, loan.scheduled_payments)
            if cap is not None and loan.interest_rate_pct > cap + 1e-9:
                violations.append({
                    "type": "rate_cap_breach", "severity": "violation",
                    "loan_id": loan.loan_id, "interest_rate_pct": loan.interest_rate_pct,
                    "cap": cap, "citation": "SBA SOP 50 10, Chapter on lending"})

        # guaranty purchases unpaid beyond window
        for p in self.config.guaranty_purchases.values():
            if loan_id and p.loan_id != loan_id:
                continue
            if p.status in ("requested", "approved") and p.payment_due_window_date:
                if _parse(p.payment_due_window_date) < asof:
                    violations.append({
                        "type": "guaranty_payment_overdue", "severity": "violation",
                        "loan_id": p.loan_id, "purchase_id": p.purchase_id,
                        "due_date": p.payment_due_window_date,
                        "citation": "SBA guaranty purchase payment policy (60 days)"})

        return {"object": "compliance_report", "as_of_date": asof.isoformat(),
                "violations": violations, "total_violations": len(violations), "clean": len(violations) == 0}


TOOL_CLASS = Sba7aDesk