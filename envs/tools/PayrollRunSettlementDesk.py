"""PayrollRunSettlementDesk - pay-run and payroll-tax settlement desk.

One Pydantic v2 state module plus one tool class.  All state lives in
`PayrollRunSettlementDesk.config` (a `PayrollRunSettlementDeskState`).
"""

from __future__ import annotations

import calendar
from datetime import date, timedelta
from typing import Dict, List, Optional, Union

from pydantic import BaseModel, ConfigDict, Field

from src.utils.decorator import tool

# ---------------------------------------------------------------------------
# domain constants (shipped reference data / statutory rates)
# ---------------------------------------------------------------------------

SSA_WAGE_BASE_2026 = 184500.0
ADDITIONAL_MEDICARE_THRESHOLD = 200000.0
ADDITIONAL_MEDICARE_RATE = 0.009
FUTA_WAGE_BASE = 7000.0
FICA_SS_RATE = 0.062
FICA_MEDICARE_RATE = 0.0145
SUPPLEMENTAL_FED_RATE = 0.22
CCPA_30X_FEDERAL_MIN_WAGE = 217.50
LOCAL_EIT_RATE = 0.01

IRS_DUE_DATES = "https://www.irs.gov/businesses/small-businesses-self-employed/employment-tax-due-dates"
IRS_941 = "https://www.irs.gov/instructions/i941"
IRS_P15T = "https://www.irs.gov/publications/p15t"
IRS_W2 = "https://www.irs.gov/forms-pubs/about-form-w-2"
DOL_30 = "https://www.dol.gov/agencies/whd/fact-sheets/30-cppa"
USC_1673 = "https://www.law.cornell.edu/uscode/text/15/1673"
GUSTO_PROC = "https://docs.gusto.com/embedded-payroll/docs/payroll-processing-request"
NACHA = "https://achdevguide.nacha.org/ach-file-details"
CA_PAYDAYS = "https://www.dir.ca.gov/dlse/FAQ_Paydays.htm"

STANDARD_DEDUCTION = {
    "single_or_mfs": 16100.0,
    "married_filing_jointly": 32200.0,
    "head_of_household": 24150.0,
}

BRACKETS = {
    "single_or_mfs": [
        (12400.0, 0.10), (50400.0, 0.12), (105700.0, 0.22), (201775.0, 0.24),
        (256225.0, 0.32), (640600.0, 0.35), (float("inf"), 0.37),
    ],
    "married_filing_jointly": [
        (24800.0, 0.10), (100800.0, 0.12), (211400.0, 0.22), (403550.0, 0.24),
        (512450.0, 0.32), (768700.0, 0.35), (float("inf"), 0.37),
    ],
    "head_of_household": [
        (17700.0, 0.10), (67450.0, 0.12), (105700.0, 0.22), (201775.0, 0.24),
        (256200.0, 0.32), (640600.0, 0.35), (float("inf"), 0.37),
    ],
}

FREQUENCY_PERIODS = {"weekly": 52, "biweekly": 26, "semi_monthly": 24, "monthly": 12}
WITHHOLDING_PERIODS = {
    "Every week": 52, "Every other week": 26, "Twice per month": 24,
    "Monthly": 12, "Quarterly": 4, "Semiannually": 2, "Annually": 1,
}

STATE_INCOME_TAX_RATES = {
    "AL": 0.0500, "AZ": 0.0250, "AR": 0.0390, "CA": 0.0600, "CO": 0.0440,
    "CT": 0.0500, "DE": 0.0520, "GA": 0.0539, "HI": 0.0750, "ID": 0.0570,
    "IL": 0.0495, "IN": 0.0300, "IA": 0.0380, "KS": 0.0520, "KY": 0.0400,
    "LA": 0.0300, "ME": 0.0715, "MD": 0.0475, "MA": 0.0500, "MI": 0.0425,
    "MN": 0.0680, "MS": 0.0470, "MO": 0.0470, "MT": 0.0490, "NE": 0.0464,
    "NJ": 0.0500, "NM": 0.0490, "NY": 0.0550, "NC": 0.0425, "ND": 0.0195,
    "OH": 0.0350, "OK": 0.0475, "OR": 0.0875, "PA": 0.0307, "RI": 0.0475,
    "SC": 0.0620, "UT": 0.0455, "VT": 0.0660, "VA": 0.0575, "WV": 0.0482,
    "WI": 0.0530,
}

SDI_EMPLOYEE_RATES = {
    "CA": 0.0120, "NJ": 0.0825, "NY": 0.0050, "PA": 0.0700, "AK": 0.0050,
    "WA": 0.0058, "HI": 0.0050, "MA": 0.0038,
}

NO_INCOME_TAX_STATES = {"AK", "FL", "NV", "NH", "SD", "TN", "TX", "WA", "WY"}

STATE_TAX_PROFILES = {
    "AL": (8000.0, 0.14, 5.34, None), "AK": (54200.0, 1.00, 5.40, 0.5),
    "AZ": (8000.0, 0.03, 8.36, None), "AR": (7000.0, 0.20, 10.10, None),
    "CA": (7000.0, 1.50, 6.20, 1.20), "CO": (30600.0, 0.56, 7.34, None),
    "CT": (27000.0, 1.10, 9.90, 0.50), "FL": (7000.0, 0.10, 5.40, None),
    "GA": (9500.0, 0.04, 8.10, None), "HI": (64500.0, 0.10, 5.60, 0.50),
    "IL": (14250.0, 0.75, 7.05, None), "NY": (17600.0, 1.625, 9.425, 0.50),
    "NJ": (44800.0, 0.50, 5.80, 8.25), "OH": (9000.0, 0.55, 10.25, None),
    "OK": (25000.0, 0.20, 5.80, None), "PA": (10000.0, 1.419, 10.3734, 7.00),
    "TX": (9000.0, 0.32, 6.32, None), "WA": (78200.0, 0.00, 6.12, 0.58),
}

STATE_FINAL_PAY_RULES = {
    "CA": ("Cal. Lab. Code 201/202", 0, CA_PAYDAYS),
    "NY": ("N.Y. Lab. Law 191", 168, "https://dol.ny.gov/wage-payment"),
    "TX": ("Tex. Lab. Code 61.014", 144, "https://www.twc.texas.gov"),
    "WA": ("RCW 49.48.010", 0, "https://www.lni.wa.gov"),
    "IL": ("820 ILCS 115/5", 0, "https://labor.illinois.gov"),
    "CO": ("C.R.S. 8-4-109", 0, "https://cdle.colorado.gov"),
    "MA": ("M.G.L. c.149 s.148", 0, "https://www.mass.gov"),
    "NJ": ("N.J.S.A. 34:11-4.3", 168, "https://www.nj.gov/labor"),
    "PA": ("43 P.S. 260.5", 0, "https://www.dli.pa.gov"),
}

EARNING_TYPES = [
    ("regular", "Regular", True, "base wages"),
    ("overtime", "Overtime (1.5x)", True, "FLSA 7(a) premium"),
    ("double_time", "Double time", True, "state/CBA premium"),
    ("holiday", "Holiday worked", True, "state premium rules"),
    ("vacation_pto", "Vacation/PTO", False, "hours only; not hours worked for OT"),
    ("sick", "Sick pay", False, "hours only"),
    ("bereavement", "Bereavement", False, "hours only"),
    ("jury_duty", "Jury duty", False, "often imputed wage"),
    ("shift_differential", "Shift differential", True, "included in the regular rate"),
    ("on_call", "On-call pay", False, "included in the regular rate"),
    ("bonus", "Bonus", False, "supplemental wage"),
    ("commission", "Commission", False, "supplemental wage"),
    ("tips_cash", "Cash tips", False, "tip reporting"),
    ("tips_paycheck", "Paycheck tips", False, "tip reporting"),
    ("back_pay", "Back pay", True, "correction runs"),
    ("imputed_income", "Imputed income", False, "imputed pay"),
]

DEDUCTION_TYPES = [
    ("401k_pretax", True, False, True, "401(k) pretax deferral"),
    ("401k_roth", False, False, False, "Roth deferral"),
    ("401k_loan_repayment", False, False, False, "plan loan repayment"),
    ("hsa_pretax", True, True, True, "HSA pretax"),
    ("fsa_health", True, True, True, "health FSA"),
    ("medical_section125", True, True, True, "Section 125 medical"),
    ("dental_posttax", False, False, True, "dental post-tax"),
    ("vision_posttax", False, False, True, "vision post-tax"),
    ("group_term_life_imputed", False, False, False, "group-term life imputed"),
    ("std_imputed", False, False, False, "short-term disability imputed"),
    ("union_dues_posttax", False, False, False, "union dues"),
    ("charitable_posttax", False, False, False, "charitable contribution"),
    ("parking_transit_commuter", True, True, True, "commuter benefit"),
    ("tuition_reimbursement_posttax", False, False, False, "tuition reimbursement"),
    ("uniform_deduction_posttax", False, False, False, "uniform deduction"),
    ("wage_assignment_creditor", False, False, False, "wage assignment"),
    ("employer_401k_match", False, False, True, "employer match"),
    ("employer_hsa", False, False, True, "employer HSA"),
    ("employer_health_contribution", False, False, True, "employer health"),
]
DEDUCTION_ATTRS = {k: (p, f, e) for (k, p, f, e, _l) in DEDUCTION_TYPES}

GARNISHMENT_TYPES = [
    ("child_support_ivd", "support_50", ["support_50", "support_55_arrears", "ccpa_25_or_30x_fed_min_wage"]),
    ("spousal_support", "support_60", ["support_60", "support_65", "support_55_arrears"]),
    ("medical_support_levy", "support_50", ["support_50", "support_60"]),
    ("creditor_garnishment", "ccpa_25_or_30x_fed_min_wage", ["ccpa_25_or_30x_fed_min_wage"]),
    ("student_loan_admin", "ccpa_25_or_30x_fed_min_wage", ["ccpa_25_or_30x_fed_min_wage"]),
    ("federal_tax_levy", "ccpa_25_or_30x_fed_min_wage", ["ccpa_25_or_30x_fed_min_wage"]),
    ("state_tax_levy", "ccpa_25_or_30x_fed_min_wage", ["ccpa_25_or_30x_fed_min_wage"]),
    ("bankruptcy_chapter13", "ccpa_25_or_30x_fed_min_wage", ["ccpa_25_or_30x_fed_min_wage", "support_50", "support_60"]),
    ("wage_assignment_voluntary", "ccpa_25_or_30x_fed_min_wage", ["ccpa_25_or_30x_fed_min_wage"]),
    ("support_arrears_order_payoff", "support_55_arrears", ["support_55_arrears", "support_65"]),
]
GARNISHMENT_ATTRS = {k: (d, allowed) for (k, d, allowed) in GARNISHMENT_TYPES}

GARNISHMENT_CAP_BASIS = [
    "ccpa_25_or_30x_fed_min_wage", "support_50", "support_55_arrears",
    "support_60", "support_65",
]

FILING_TYPES = [
    ("form_941", "federal", "quarterly", "last day of the month after quarter end; +10 days when deposited timely", IRS_DUE_DATES),
    ("form_941_schedule_b", "federal", "quarterly", "filed with Form 941 by semiweekly depositors", IRS_941),
    ("form_944", "federal", "annual", "Jan 31 following the tax year", IRS_DUE_DATES),
    ("form_940", "federal", "annual", "Jan 31; +10 days when FUTA deposited timely", IRS_DUE_DATES),
    ("form_943", "federal", "annual", "Jan 31 for agricultural employers", IRS_DUE_DATES),
    ("form_945", "federal", "annual", "Jan 31 for nonpayroll withheld income", IRS_DUE_DATES),
    ("form_w2_w3", "SSA", "annual", "Jan 31 to SSA and to employees", IRS_W2),
    ("form_1099_nec_1096", "federal", "annual", "Jan 31", IRS_DUE_DATES),
    ("state_ui_quarterly", "state", "quarterly", "last day of the month after quarter end", IRS_DUE_DATES),
    ("state_withholding_quarterly", "state", "quarterly", "last day of the month after quarter end", IRS_DUE_DATES),
    ("local_eit_quarterly", "local", "quarterly", "quarterly local EIT return", IRS_DUE_DATES),
    ("futa_schedule_a", "federal", "annual", "attached to Form 940 in credit-reduction states", IRS_DUE_DATES),
]

DEADLINE_CATEGORIES = [
    ("pay_run_debit_cutoff", "payroll_status_meta.initial_debit_cutoff_time",
     "fund before the cutoff", "check date moves; payroll late", GUSTO_PROC),
    ("semiweekly_deposit", "check_date",
     "paid Wed-Fri -> following Wed; paid Sat-Tue -> following Fri",
     "late deposit penalty; DEPOSIT_OVERDUE", IRS_DUE_DATES),
    ("monthly_deposit", "check_date", "15th of the following month",
     "late deposit penalty; DEPOSIT_OVERDUE", IRS_DUE_DATES),
    ("next_day_deposit", "day_accumulated_total", "next business day when >= $100,000",
     "the next-day rule overrides the monthly/semiweekly schedule", IRS_DUE_DATES),
    ("futa_quarterly_deposit", "quarter_end", "last day of the month after quarter end when >= $500",
     "carried forward or paid with Form 940", IRS_DUE_DATES),
    ("form_941_filing", "quarter_end",
     "last day of the month after quarter end, +10 days when deposited timely",
     "failure-to-file penalty", IRS_DUE_DATES),
    ("form_941_schedule_b_filing", "quarter_end", "filed with Form 941", "invalid return", IRS_941),
    ("form_940_filing", "quarter_end", "Jan 31, +10 days when funded timely", "failure-to-file penalty", IRS_DUE_DATES),
    ("w2_ssa_filing", "year_end", "Jan 31 to SSA", "SSA penalty", IRS_W2),
    ("w2_employee_furnishing", "year_end", "Jan 31 to employees", "employee penalty notice", IRS_W2),
    ("state_ui_quarterly_filing", "quarter_end", "last day of the month after quarter end",
     "state late-filing penalty", IRS_DUE_DATES),
    ("state_withholding_quarterly_filing", "quarter_end", "last day of the month after quarter end",
     "state late-filing penalty", IRS_DUE_DATES),
    ("final_pay_deadline", "termination_date", "CA: 0 hours on discharge; 72 hours on quit without notice",
     "waiting-time penalties under Cal. Lab. Code 203", CA_PAYDAYS),
    ("off_cycle_correction_window", "check_date", "corrections within the current quarter",
     "W-2C and amended returns required later", IRS_W2),
]

ACH_SEC_CODES = [
    ("PPD", "Prearranged payment/deposit", "employee net-pay credits"),
    ("PPD+", "PPD with one addenda record", "employee net-pay credits with remittance data"),
    ("CCD", "Corporate credit or debit", "employer payroll funding debit"),
    ("CCD+", "CCD with one addenda record", "corporate payment with remittance data"),
    ("CTX", "Corporate trade exchange", "up to 9,999 addenda records"),
    ("WEB", "Internet-initiated entry", "consumer debit authorized over the internet"),
    ("TEL", "Telephone-initiated entry", "consumer debit authorized by telephone"),
    ("RCK", "Re-presented check entry", "paper check returned for insufficient funds"),
    ("IAT", "International ACH transaction", "cross-border entry"),
]

ACH_TRANSACTION_CODES = [
    ("22", "credit to a checking account"),
    ("27", "debit to a checking account"),
    ("32", "credit to a savings account"),
    ("37", "debit to a savings account"),
    ("23", "prenotification credit to checking"),
    ("28", "prenotification debit to checking"),
    ("24", "zero-dollar credit with addenda"),
    ("29", "zero-dollar debit with addenda"),
    ("33", "prenotification credit to savings"),
    ("34", "zero-dollar credit to savings"),
    ("38", "prenotification debit to savings"),
    ("39", "zero-dollar debit to savings"),
]

PAYROLL_BLOCKER_TYPES = [
    ("employee_compensations", "net_pay", "invalid_attribute_value", "modify pay, remove withholding or exclude employee"),
    ("base", "deadline", "invalid_attribute_value", "recalculate payroll to refresh dates"),
    ("base", "internal_error", "internal_error", "retry the processing request"),
    ("submission", "unresolved", "unresolved", "submit_wire, submit_bank_screenshot"),
    ("submission", "resolved", "resolved", ""),
    ("credit", "unresolved", "unresolved", "respond_to_high_risk_fraud_rfi"),
    ("credit", "pending_review", "pending_review", "wait_for_reverse_wire"),
    ("credit", "resolved", "resolved", ""),
    ("credit", "failed", "failed", "submit_bank_screenshot"),
]

W2_BOXES = [
    ("1", "Wages, tips, other compensation"),
    ("2", "Federal income tax withheld"),
    ("3", "Social security wages"),
    ("4", "Social security tax withheld"),
    ("5", "Medicare wages and tips"),
    ("6", "Medicare tax withheld"),
    ("7", "Social security tips"),
    ("10", "Dependent care benefits"),
    ("11", "Nonqualified plans"),
    ("12", "Codes D / DD / W / AA"),
    ("13", "Statutory employee / Retirement plan / Third-party sick pay"),
    ("14", "Other"),
    ("15", "State and Employer state ID"),
    ("16", "State wages, tips, etc."),
    ("17", "State income tax"),
    ("18", "Local wages, tips, etc."),
    ("19", "Local income tax"),
    ("20", "Locality name"),
]

WITHHOLDING_PAY_PERIODS = [
    "Every week", "Every other week", "Twice per month", "Monthly",
    "Quarterly", "Semiannually", "Annually",
]

OFF_CYCLE_REASONS = [
    "Adhoc", "Benefit reversal", "Bonus", "Correction", "Dismissed employee",
    "Hired employee", "Wage correction", "Tax reconciliation", "Reversal",
    "Disability insurance distribution", "Transition from old pay schedule",
]

PAYMENT_SPEEDS = ["four_day", "two_day", "fast_ach", "same_day"]
DEPOSITOR_SCHEDULES = ["monthly", "semiweekly"]

FEDERAL_HOLIDAYS = {
    "2025-01-01", "2025-01-20", "2025-02-17", "2025-05-26", "2025-06-19",
    "2025-07-04", "2025-09-01", "2025-10-13", "2025-11-11", "2025-11-27",
    "2025-12-25",
    "2026-01-01", "2026-01-19", "2026-02-16", "2026-05-25", "2026-06-19",
    "2026-07-03", "2026-09-07", "2026-10-12", "2026-11-11", "2026-11-26",
    "2026-12-25",
    "2027-01-01", "2027-01-18", "2027-02-15", "2027-05-31", "2027-06-18",
    "2027-07-05", "2027-09-06", "2027-10-11", "2027-11-11", "2027-11-25",
    "2027-12-24",
}


# ---------------------------------------------------------------------------
# pure date helpers
# ---------------------------------------------------------------------------

def _add_days(day: str, n: int) -> str:
    return (date.fromisoformat(day) + timedelta(days=n)).isoformat()


def _is_business_day(day: str) -> bool:
    return date.fromisoformat(day).weekday() < 5 and day not in FEDERAL_HOLIDAYS


def _roll_forward(day: str) -> str:
    cur = day
    for _ in range(15):
        if _is_business_day(cur):
            return cur
        cur = _add_days(cur, 1)
    return cur


def _next_business_day(day: str) -> str:
    return _roll_forward(_add_days(day, 1))


def _last_day_of_month(year: int, month: int) -> str:
    return date(year, month, calendar.monthrange(year, month)[1]).isoformat()


def _quarter_end(day: str) -> str:
    d = date.fromisoformat(day)
    last_month = ((d.month - 1) // 3) * 3 + 3
    return _last_day_of_month(d.year, last_month)


def _month_after(day: str) -> str:
    d = date.fromisoformat(day)
    y, m = d.year, d.month + 1
    if m > 12:
        y, m = y + 1, 1
    return _last_day_of_month(y, m)


def _days_between(a: str, b: str) -> int:
    return (date.fromisoformat(b) - date.fromisoformat(a)).days


def _bracket_tax(annual: float, status: str) -> float:
    table = BRACKETS.get(status, BRACKETS["single_or_mfs"])
    tax = 0.0
    lower = 0.0
    for upper, rate in table:
        if annual <= lower:
            break
        tax += (min(annual, upper) - lower) * rate
        lower = upper
    return tax


def _money(x: float) -> str:
    return f"{round(float(x), 2) + 0.0:.2f}"


def _valid_routing(routing: str) -> bool:
    if not isinstance(routing, str) or len(routing) != 9 or not routing.isdigit():
        return False
    d = [int(c) for c in routing]
    return (3 * (d[0] + d[3] + d[6]) + 7 * (d[1] + d[4] + d[7]) + (d[2] + d[5] + d[8])) % 10 == 0


# ---------------------------------------------------------------------------
# Pydantic v2 models
# ---------------------------------------------------------------------------

class Address(BaseModel):
    """US mailing address used on 941/940/W-3."""
    street: str = Field(default="", description="Street address line.")
    city: str = Field(default="", description="City.")
    state: str = Field(default="", description="Two-letter state code.")
    postal_code: str = Field(default="", description="ZIP or ZIP+4.")
    country: str = Field(default="US", description="Country code.")


class FundingAccount(BaseModel):
    """Bank account debited for each funded pay run."""
    bank_name: str = Field(default="", description="Bank name.")
    routing_number: str = Field(default="", description="Nine-digit ABA routing number.")
    account_number_masked: str = Field(default="", description="Masked account identifier.")
    account_type: str = Field(default="checking", description="checking or savings.")
    verified_at: str = Field(default="", description="Date the account was verified.")


class ThirdPartyDesignee(BaseModel):
    """Reporting agent / Form 8655 designee used for EFTPS deposits."""
    name: str = Field(default="", description="Designee name.")
    ein: str = Field(default="", description="Designee EIN.")
    pin: str = Field(default="", description="EFTPS PIN.")
    eftps_enrolled: bool = Field(default=False, description="Whether EFTPS enrollment is complete.")


class PolicyWindows(BaseModel):
    """Named windows every derived deadline reads."""
    payment_speed_four_day_cutoff_days: int = Field(default=4, ge=0, description="Days before the check date that four_day funding must occur.")
    two_day_cutoff_days: int = Field(default=2, ge=0, description="Days before the check date that two_day funding must occur.")
    fast_ach_cutoff_days: int = Field(default=1, ge=0, description="Days before the check date that fast_ach funding must occur.")
    same_day_cutoff_hour: str = Field(default="11:00", description="Cutoff hour for same_day funding.")
    monthly_deposit_day: int = Field(default=15, ge=1, le=31, description="Day of the following month a monthly deposit is due.")
    semiweekly_deposit_wed_fri_offset_days: Dict[str, int] = Field(default={"wed": 7, "thu": 6, "fri": 5}, description="Offset to the following Wednesday for Wed/Thu/Fri pay dates.")
    semiweekly_deposit_sat_tue_offset_days: int = Field(default=5, ge=0, description="Offset to the following Friday for Sat-Tue pay dates.")
    next_day_deposit_threshold: int = Field(default=100000, ge=0, description="Accumulated single-day tax that triggers the next-day deposit rule.")
    futa_deposit_threshold: int = Field(default=500, ge=0, description="Quarterly FUTA amount that must be deposited.")
    filing_extension_days_timely_deposit: int = Field(default=10, ge=0, description="Extra days added when all taxes were deposited timely.")
    final_pay_ca_discharge_hours: int = Field(default=0, ge=0, description="Hours allowed for final pay at discharge in CA.")
    final_pay_ca_quit_no_notice_hours: int = Field(default=72, ge=0, description="Hours allowed for final pay on a quit without notice in CA.")


class Company(BaseModel):
    """The client employer account seed."""
    company_uuid: str = Field(default="", description="Employer key carried on every resource.")
    legal_name: str = Field(default="", description="Registered employer name.")
    ein: str = Field(default="00-0000000", pattern=r"^\d{2}-\d{7}$", description="Employer Identification Number.")
    entity_type: str = Field(default="llc", description="sole_prop, partnership, s_corp, c_corp, llc or non_profit.")
    filing_address: Address = Field(default_factory=Address, description="Address used on 941/940/W-3.")
    primary_state: str = Field(default="CA", description="Two-letter state of legal domicile.")
    depositor_schedule: str = Field(default="monthly", description="Read-only depositor schedule: monthly or semiweekly.")
    depositor_schedule_effective_year: int = Field(default=2026, ge=2000, description="Year the depositor schedule was set.")
    futa_rate_effective: float = Field(default=0.006, ge=0.0, description="FUTA rate after the 5.4 percent credit.")
    funding_account: FundingAccount = Field(default_factory=FundingAccount, description="Account debited for funded runs.")
    payment_speed: str = Field(default="four_day", description="four_day, two_day, fast_ach or same_day.")
    third_party_designee: Optional[ThirdPartyDesignee] = Field(default=None, description="Reporting agent used for EFTPS deposits.")
    policy_windows: PolicyWindows = Field(default_factory=PolicyWindows, description="Named deadline windows.")
    today: str = Field(default="2026-06-30", description="Simulated current date YYYY-MM-DD.")


class WorkLocation(BaseModel):
    """One row per state (and local taxing authority) where employees work."""
    location_id: str = Field(default="", description="Location key.")
    state: str = Field(default="", description="Two-letter work state.")
    city: str = Field(default="", description="Optional city for local tax assignment.")
    postal_code: str = Field(default="", description="Optional postal code.")
    sui_account_number: Optional[str] = Field(default=None, description="State unemployment account; required before wages are paid in-state.")
    sui_rate_effective: float = Field(default=0.0, ge=0.0, description="Experience-rated employer SUI rate.")
    sui_wage_base: float = Field(default=7000.0, ge=0.0, description="Per-employee SUI wage cap.")
    sdi_employee_rate: Optional[float] = Field(default=None, ge=0.0, description="Employee-paid disability rate if any.")
    local_tax_code: Optional[str] = Field(default=None, description="Local EIT / occupational privilege code.")
    reciprocity_state: Optional[str] = Field(default=None, description="Resident state whose certificate exempts the employee.")


class Employee(BaseModel):
    """Payroll projection of an HRRecords worker."""
    employee_uuid: str = Field(default="", description="Payroll-side key.")
    employee_id: str = Field(default="0000", pattern=r"^[0-9]{4,9}$", description="Authoritative employee id from HRRecords.")
    first_name: str = Field(default="", description="Legal first name.")
    last_name: str = Field(default="", description="Legal last name.")
    ssn_last_four: str = Field(default="0000", pattern=r"^\d{4}$", description="Masked SSN last four.")
    work_location_id: str = Field(default="", description="FK WorkLocation.")
    residence_state: str = Field(default="CA", description="Two-letter residence state.")
    flsa_status: str = Field(default="non_exempt", description="exempt or non_exempt.")
    pay_type: str = Field(default="hourly", description="hourly or salary.")
    pay_group: str = Field(default="default", description="Employees sharing a pay schedule.")
    hire_date: str = Field(default="2024-01-01", description="First day for proration.")
    termination_date: Optional[str] = Field(default=None, description="Nullable termination date.")
    status: str = Field(default="active", description="Read-only active or terminated.")
    payment_method: str = Field(default="direct_deposit", description="direct_deposit or check.")


class Compensation(BaseModel):
    """Effective-dated rate the calculator uses."""
    compensation_uuid: str = Field(default="", description="Compensation key.")
    employee_uuid: str = Field(default="", description="FK Employee.")
    rate: str = Field(default="0.00", description="Decimal amount as a string.")
    rate_type: str = Field(default="hourly", description="hourly, annual or per_pay_period.")
    payment_unit: str = Field(default="Hour", description="Hour, Year, Week, Month or Pay period.")
    effective_date: str = Field(default="2026-01-01", description="Rate in force on the pay-period end date wins.")
    flsa_status: str = Field(default="non_exempt", description="Must agree with the Employee row.")
    change_reason: str = Field(default="hire", description="hire, promotion, merit, market_adjustment or correction.")


class BankAccount(BaseModel):
    """Employee direct-deposit split destination."""
    bank_account_uuid: str = Field(default="", description="Bank account key.")
    employee_uuid: str = Field(default="", description="FK Employee.")
    routing_number: str = Field(default="", description="Nine-digit ABA routing number.")
    account_number_masked: str = Field(default="", description="Account identifier; masked in reads.")
    account_type: str = Field(default="checking", description="checking or savings.")
    allocation_type: str = Field(default="remainder", description="amount, percent or remainder.")
    allocation_value: str = Field(default="", description="Amount or percent when allocation_type is not remainder.")
    priority: int = Field(default=1, ge=1, le=10, description="Order of the split deposit.")
    payout_status: str = Field(default="needs_verification", description="active or needs_verification.")


class FederalTaxElection(BaseModel):
    """Form W-4 input consumed by the withholding engine."""
    employee_uuid: str = Field(default="", description="FK Employee.")
    w4_version: str = Field(default="2020_or_later", description="2020_or_later or 2019_or_earlier.")
    filing_status: str = Field(default="single_or_mfs", description="single_or_mfs, married_filing_jointly or head_of_household.")
    step2_checkbox: bool = Field(default=False, description="Multiple-jobs checkbox.")
    step3_dependents_amount: str = Field(default="0.00", description="Annual reduction for credits and dependents.")
    step4a_other_income: str = Field(default="0.00", description="Annual wage increase.")
    step4b_deductions: str = Field(default="0.00", description="Annual wage decrease.")
    step4c_extra_withholding: str = Field(default="0.00", description="Per-pay-period extra withholding.")
    exempt: bool = Field(default=False, description="No income-tax withholding.")
    nonresident_alien: bool = Field(default=False, description="Adds the published per-period wage adjustment.")
    lock_in_letter: bool = Field(default=False, description="IRS-mandated filing-status caps.")
    effective_date: str = Field(default="2026-01-01", description="Date the election took effect.")


class StateTaxElection(BaseModel):
    """State equivalent of Form W-4 or a no-tax-state marker."""
    employee_uuid: str = Field(default="", description="FK Employee.")
    state: str = Field(default="", description="Two-letter withholding state.")
    state_form: str = Field(default="", description="State form key such as CA_DE-4.")
    resident_state: str = Field(default="", description="Two-letter residence state.")
    filing_status: Optional[str] = Field(default=None, description="State-specific filing status.")
    allowances: Optional[int] = Field(default=None, ge=0, description="State-specific allowance count.")
    additional_withholding: str = Field(default="0.00", description="Fixed per-period addition.")
    exempt: bool = Field(default=False, description="Exempt where the state permits.")
    reciprocity_certificate_on_file: bool = Field(default=False, description="Suppresses resident-state withholding.")
    effective_date: str = Field(default="2026-01-01", description="Date the election took effect.")


class Earning(BaseModel):
    """Per-run earning line consumed by gross-to-net calculation."""
    earning_uuid: str = Field(default="", description="Earning line key.")
    pay_run_uuid: str = Field(default="", description="FK PayRun.")
    employee_uuid: str = Field(default="", description="FK Employee.")
    earning_type: str = Field(default="regular", description="Key of earning_types.")
    hours: Optional[float] = Field(default=None, ge=0.0, description="Hours for hour-based types.")
    rate: Optional[str] = Field(default=None, description="Base rate for the line.")
    multiplier: float = Field(default=1.0, ge=0.0, description="1.0, 1.5 for overtime, 2.0 for double time.")
    amount: str = Field(default="0.00", description="Computed line value.")
    taxable: bool = Field(default=True, description="Whether the line is taxable wages.")


class Deduction(BaseModel):
    """Recurring benefit, union or charitable deduction."""
    deduction_uuid: str = Field(default="", description="Deduction key.")
    employee_uuid: str = Field(default="", description="FK Employee.")
    deduction_type: str = Field(default="401k_pretax", description="Key of deduction_types.")
    amount: Optional[str] = Field(default=None, description="Fixed amount when not a percentage.")
    percent: Optional[float] = Field(default=None, ge=0.0, le=1.0, description="Percentage of basis.")
    basis: Optional[str] = Field(default=None, description="gross, federal_taxable or net.")
    pretax: bool = Field(default=False, description="Derived from the reference table.")
    fica_exempt: bool = Field(default=False, description="Derived from the reference table.")
    employer_contribution: str = Field(default="0.00", description="Employer match, added to employer cost only.")
    annual_goal: Optional[str] = Field(default=None, description="Annual limit that stops the deduction.")
    effective_date: str = Field(default="2026-01-01", description="Start date.")
    end_date: Optional[str] = Field(default=None, description="Nullable end date; null means open.")


class Garnishment(BaseModel):
    """Court or agency withholding order applied under a statutory cap."""
    garnishment_uuid: str = Field(default="", description="Garnishment key.")
    employee_uuid: str = Field(default="", description="FK Employee.")
    garnishment_type: str = Field(default="creditor_garnishment", description="Key of garnishment_types.")
    case_number: str = Field(default="", description="Court or agency docket.")
    issuing_agency: str = Field(default="", description="Agency that issued the order.")
    payee_name: str = Field(default="", description="Payee to whom withheld money is remitted.")
    remittance_address: str = Field(default="", description="Remittance address.")
    amount: Optional[str] = Field(default=None, description="Fixed per-period withhold.")
    percent_of_disposable: Optional[float] = Field(default=None, ge=0.0, le=1.0, description="Percentage of disposable earnings.")
    cap_basis: str = Field(default="ccpa_25_or_30x_fed_min_wage", description="Cap band the engine applies.")
    cap_applied: str = Field(default="ccpa_25_or_30x_fed_min_wage", description="Cap band actually applied.")
    arrears_amount: str = Field(default="0.00", description="Raises the support cap to the arrears band.")
    start_date: str = Field(default="2026-01-01", description="Date the order starts.")
    end_date: Optional[str] = Field(default=None, description="Date the order was released.")
    total_withholding_status: str = Field(default="active", description="active, terminated or suspended.")


class PaySchedule(BaseModel):
    """Schedule used to open pay runs."""
    pay_schedule_uuid: str = Field(default="", description="Schedule key.")
    frequency: str = Field(default="biweekly", description="weekly, biweekly, semi_monthly or monthly.")
    anchor_date: str = Field(default="2025-12-29", description="First pay-period start.")
    check_date_offset_days: int = Field(default=5, ge=0, description="Days after the period end that is payday.")
    pay_group: str = Field(default="default", description="Employees assigned to this schedule.")


class PayPeriod(BaseModel):
    """Concrete pay period."""
    pay_period_id: str = Field(default="", description="Period key.")
    pay_schedule_uuid: str = Field(default="", description="Owning schedule.")
    start_date: str = Field(default="", description="Period start.")
    end_date: str = Field(default="", description="Period end.")
    check_date: str = Field(default="", description="Date employees are paid.")
    deadline_at: str = Field(default="", description="Deadline timestamp for the period.")
    status: str = Field(default="open", description="open, processing or closed.")


class PayPeriodRef(BaseModel):
    """Pay period reference carried on a pay run."""
    start_date: str = Field(default="", description="Period start.")
    end_date: str = Field(default="", description="Period end.")
    pay_schedule_uuid: str = Field(default="", description="Owning schedule.")


class PayrollStatusMeta(BaseModel):
    """Read-only timing meta for a pay run."""
    cancellable: bool = Field(default=True, description="Whether the run may still be voided.")
    expected_check_date: str = Field(default="", description="Current expected check date.")
    initial_check_date: str = Field(default="", description="Check date when the run was created.")
    expected_debit_time: str = Field(default="", description="Current debit cutoff timestamp.")
    payroll_late: bool = Field(default=False, description="expected_check_date > initial_check_date.")
    initial_debit_cutoff_time: str = Field(default="", description="Cutoff when the run was created.")


class PayrollTotals(BaseModel):
    """Read-only gross-to-net totals."""
    gross_pay: str = Field(default="0.00", description="Total gross pay.")
    net_pay: str = Field(default="0.00", description="Total employee net pay.")
    employee_taxes: str = Field(default="0.00", description="Employee taxes withheld.")
    employer_taxes: str = Field(default="0.00", description="Employer payroll taxes.")
    benefits: str = Field(default="0.00", description="Employer benefit contributions.")
    employee_benefits_deductions: str = Field(default="0.00", description="Employee deductions.")
    reimbursements: str = Field(default="0.00", description="Non-taxable reimbursements.")
    imputed_pay: str = Field(default="0.00", description="Taxable imputed income.")
    check_amount: str = Field(default="0.00", description="Net pay issued by check.")
    child_support_debit: str = Field(default="0.00", description="Support withholding remitted separately.")
    net_pay_debit: str = Field(default="0.00", description="Net pay plus child-support debit.")
    tax_debit: str = Field(default="0.00", description="Employee plus employer taxes.")
    reimbursement_debit: str = Field(default="0.00", description="Reimbursement funding leg.")
    company_debit: str = Field(default="0.00", description="Total amount debited from the funding account.")
    employee_bonuses: str = Field(default="0.00", description="Bonus earnings.")
    employee_commissions: str = Field(default="0.00", description="Commission earnings.")
    employee_cash_tips: str = Field(default="0.00", description="Cash tip earnings.")
    employee_paycheck_tips: str = Field(default="0.00", description="Paycheck tip earnings.")
    additional_earnings: str = Field(default="0.00", description="Other additional earnings.")
    other_deductions: str = Field(default="0.00", description="Other deductions.")
    deferred_payroll_taxes: str = Field(default="0.00", description="Deferred payroll taxes.")


class Blocker(BaseModel):
    """Submission or credit blocker on a pay run."""
    blocker_type: str = Field(default="", description="Blocker family.")
    blocker_name: str = Field(default="", description="Blocker identifier.")
    unblock_options: List[str] = Field(default_factory=list, description="Available unblock actions.")
    selected_option: Optional[str] = Field(default=None, description="Chosen unblock action.")
    status: str = Field(default="unresolved", description="unresolved, pending_review, resolved or failed.")


class NestedError(BaseModel):
    """One nested processing error."""
    error_key: str = Field(default="", description="Error key.")
    category: str = Field(default="", description="Error category.")
    message: str = Field(default="", description="Human-readable message.")


class ErrorGroup(BaseModel):
    """A processing error, optionally wrapping nested errors."""
    error_key: str = Field(default="", description="Error key.")
    category: str = Field(default="", description="Error category.")
    message: str = Field(default="", description="Human-readable message.")
    employee_uuid: Optional[str] = Field(default=None, description="Employee the error belongs to.")
    errors: List[NestedError] = Field(default_factory=list, description="Nested errors.")


class ProcessingRequest(BaseModel):
    """Asynchronous processing sub-state."""
    status: str = Field(default="", description="calculating, calculate_success, submitting, submit_success or processing_failed.")
    errors: List[ErrorGroup] = Field(default_factory=list, description="Processing errors.")


class PaymentSpeedChanged(BaseModel):
    """Records a payment-speed driven check-date move."""
    original_check_date: str = Field(default="", description="Check date before the move.")
    current_check_date: str = Field(default="", description="Check date after the move.")
    original_debit_date: str = Field(default="", description="Debit date before the move.")
    current_debit_date: str = Field(default="", description="Debit date after the move.")
    reason: str = Field(default="", description="Reason for the change.")


class Deadline(BaseModel):
    """Derived obligation with a due date."""
    deadline_id: str = Field(default="", description="Deadline key.")
    category: str = Field(default="", description="Key of deadline_categories.")
    entity_ref: str = Field(default="", description="payrun_, liab_, filing_ or emp_ reference.")
    obligation: str = Field(default="", description="Human-readable obligation.")
    basis_field: str = Field(default="", description="Field the deadline is derived from.")
    basis_at: str = Field(default="", description="Value of the basis field.")
    due_at: str = Field(default="", description="Derived due date or timestamp.")
    days_remaining: int = Field(default=0, description="Days remaining against company.today.")
    status: str = Field(default="upcoming", description="upcoming, due_soon, overdue, met, missed or waived.")
    consequence: str = Field(default="", description="Consequence of missing the deadline.")
    source: str = Field(default="", description="Statutory or source URL.")


class TaxLiability(BaseModel):
    """Derivative jurisdiction tax obligation."""
    liability_id: str = Field(default="", description="Liability key.")
    pay_run_uuid: str = Field(default="", description="Originating pay run.")
    jurisdiction: str = Field(default="", description="federal_941, federal_futa, state_XX_withholding, ...")
    tax_type: str = Field(default="", description="federal_income_tax, social_security, sui, ...")
    period_start: str = Field(default="", description="Tax period start.")
    period_end: str = Field(default="", description="Tax period end.")
    payment_date: str = Field(default="", description="Pay date that starts the deposit clock.")
    amount: str = Field(default="0.00", description="Liability amount.")
    depositor_schedule: str = Field(default="monthly", description="monthly or semiweekly.")
    due_date: str = Field(default="", description="Schedule-derived deposit due date.")
    rule_applied: str = Field(default="", description="Deposit rule actually applied.")
    status: str = Field(default="accrued", description="accrued, scheduled, deposited, filed or overdue.")
    day_accumulated_total: str = Field(default="0.00", description="Accumulated total for the next-day rule.")


class TaxDeposit(BaseModel):
    """Settlement of one or more tax liabilities."""
    deposit_id: str = Field(default="", description="Deposit key.")
    liability_ids: List[str] = Field(default_factory=list, description="Liabilities settled.")
    jurisdiction: str = Field(default="", description="Jurisdiction deposited to.")
    amount: str = Field(default="0.00", description="Deposit amount.")
    method: str = Field(default="eftps", description="eftps, state_ach or same_day_wire.")
    tax_period_end: str = Field(default="", description="Tax period end.")
    ein: str = Field(default="", description="Employer Identification Number.")
    scheduled_date: str = Field(default="", description="Date the deposit is scheduled.")
    settled_date: str = Field(default="", description="Date the deposit settled.")
    confirmation_number: str = Field(default="", description="Agency confirmation number.")
    status: str = Field(default="scheduled", description="scheduled, submitted, settled or returned.")
    late: bool = Field(default=False, description="Whether the deposit settled after the due date.")


class TaxFiling(BaseModel):
    """Quarterly or annual return in the filing calendar."""
    filing_id: str = Field(default="", description="Filing key.")
    form_type: str = Field(default="", description="Key of filing_types.")
    jurisdiction: str = Field(default="federal", description="federal, SSA, state_CA, ...")
    tax_year: int = Field(default=2026, ge=2000, description="Tax year.")
    period: str = Field(default="", description="Quarter or year, e.g. 2026Q2.")
    due_date: str = Field(default="", description="Statutory due date.")
    extended_due_date: Optional[str] = Field(default=None, description="The +10-day timely-deposit date.")
    status: str = Field(default="open", description="open, ready, filed, amended or overdue.")
    total_tax_liability: str = Field(default="0.00", description="Total liability reported.")
    total_deposits: str = Field(default="0.00", description="Total deposits credited.")
    balance_due: str = Field(default="0.00", description="Balance due on filing.")
    filed_at: Optional[str] = Field(default=None, description="Filing timestamp.")
    confirmation_number: Optional[str] = Field(default=None, description="Agency confirmation number.")
    attachments: List[str] = Field(default_factory=list, description="Attached forms such as form_941_schedule_b.")


class AchEntry(BaseModel):
    """NACHA entry detail record."""
    transaction_code: str = Field(default="22", description="22/27/32/37/23/28/24/29.")
    receiving_dfi_identification: str = Field(default="", description="Eight-digit receiving DFI.")
    check_digit: str = Field(default="", description="Ninth routing digit.")
    dfi_account_number: str = Field(default="", description="Account number at the receiving DFI.")
    amount: str = Field(default="0.00", description="Entry amount.")
    identification_number: str = Field(default="", description="Individual identification number.")
    receiving_name: str = Field(default="", description="Receiving party name.")
    addenda_indicator: str = Field(default="0", description="Addenda indicator.")
    trace_number: str = Field(default="", description="Fifteen-digit trace number.")


class AchBatchControl(BaseModel):
    """NACHA batch control record totals."""
    entry_addenda_count: int = Field(default=0, ge=0, description="Entry and addenda count.")
    entry_hash: str = Field(default="0", description="Sum of receiving DFI identifications.")
    total_debit_entry_dollar_amount: str = Field(default="0.00", description="Batch debit total.")
    total_credit_entry_dollar_amount: str = Field(default="0.00", description="Batch credit total.")


class AchBatch(BaseModel):
    """NACHA batch."""
    service_class_code: str = Field(default="220", description="220 credits only, 225 debits only, 200 mixed.")
    company_name: str = Field(default="", description="Company name.")
    company_identification: str = Field(default="", description="Company identification.")
    sec_code: str = Field(default="PPD", description="PPD for employee credits, CCD for the funding debit.")
    company_entry_description: str = Field(default="PAYROLL", description="Entry description.")
    effective_entry_date: str = Field(default="", description="Effective entry date YYMMDD.")
    originating_dfi_identification: str = Field(default="", description="Originating DFI identification.")
    batch_number: int = Field(default=1, ge=0, description="Batch number.")
    entries: List[AchEntry] = Field(default_factory=list, description="Entry detail records.")
    batch_control: AchBatchControl = Field(default_factory=AchBatchControl, description="Batch control totals.")


class AchFileControl(BaseModel):
    """NACHA file control record."""
    batch_count: int = Field(default=0, ge=0, description="Number of batches.")
    block_count: int = Field(default=0, ge=0, description="Number of blocks.")
    entry_addenda_count: int = Field(default=0, ge=0, description="Entry and addenda count.")
    entry_hash: str = Field(default="0", description="Sum of batch entry hashes.")
    total_debit_entry_dollar_amount: str = Field(default="0.00", description="File debit total.")
    total_credit_entry_dollar_amount: str = Field(default="0.00", description="File credit total.")


class FundingFile(BaseModel):
    """NACHA file that settles a funded pay run."""
    funding_file_id: str = Field(default="", description="Funding file key.")
    pay_run_uuid: str = Field(default="", description="Run the file settles.")
    file_creation_date: str = Field(default="", description="YYMMDD.")
    file_creation_time: str = Field(default="", description="HHMM.")
    immediate_destination: str = Field(default="", description="Receiving institution routing, blank-prefixed.")
    immediate_origin: str = Field(default="", description="Originator routing or company id.")
    file_id_modifier: str = Field(default="A", description="A-Z or 0-9.")
    record_size: str = Field(default="094", description="Record size.")
    blocking_factor: str = Field(default="10", description="Blocking factor.")
    format_code: str = Field(default="1", description="Format code.")
    batches: List[AchBatch] = Field(default_factory=list, description="Batches in the file.")
    entries: List[AchEntry] = Field(default_factory=list, description="All entry detail records.")
    file_control: AchFileControl = Field(default_factory=AchFileControl, description="File control totals.")
    raw_records: List[str] = Field(default_factory=list, description="Ninety-four character NACHA records.")


class TaxLine(BaseModel):
    """One tax amount within a payslip."""
    name: str = Field(default="", description="Tax name.")
    jurisdiction: str = Field(default="", description="Tax jurisdiction.")
    amount: str = Field(default="0.00", description="Tax amount.")
    employer: bool = Field(default=False, description="Whether the tax is employer-paid.")


class PayslipDeductionLine(BaseModel):
    """One deduction within a payslip."""
    deduction_type: str = Field(default="", description="Deduction type key.")
    employee_amount: str = Field(default="0.00", description="Employee-paid amount.")
    employer_amount: str = Field(default="0.00", description="Employer-paid amount.")
    pretax: bool = Field(default=False, description="Whether the deduction is pretax.")


class PayslipGarnishmentLine(BaseModel):
    """One garnishment within a payslip."""
    garnishment_uuid: str = Field(default="", description="Garnishment key.")
    amount: str = Field(default="0.00", description="Amount withheld.")
    remitted_to: str = Field(default="", description="Payee the money is remitted to.")
    cap_applied: str = Field(default="", description="Cap band applied.")


class YtdBlock(BaseModel):
    """W-2 aligned year-to-date block."""
    box1_wages: str = Field(default="0.00", description="Wages, tips and other compensation.")
    box2_fed_income_tax: str = Field(default="0.00", description="Federal income tax withheld.")
    box3_ss_wages: str = Field(default="0.00", description="Social security wages.")
    box4_ss_tax: str = Field(default="0.00", description="Social security tax withheld.")
    box5_medicare_wages: str = Field(default="0.00", description="Medicare wages and tips.")
    box6_medicare_tax: str = Field(default="0.00", description="Medicare tax withheld.")
    additional_medicare_wages: str = Field(default="0.00", description="Wages above the additional-Medicare threshold.")


class Payslip(BaseModel):
    """Employee-level gross-to-net breakdown within a run."""
    payslip_uuid: str = Field(default="", description="Payslip key.")
    pay_run_uuid: str = Field(default="", description="FK PayRun.")
    employee_uuid: str = Field(default="", description="FK Employee.")
    employee_id: str = Field(default="", description="Authoritative employee id.")
    hours: float = Field(default=0.0, ge=0.0, description="Regular hours.")
    overtime_hours: float = Field(default=0.0, ge=0.0, description="Overtime hours.")
    pto_hours: float = Field(default=0.0, ge=0.0, description="PTO hours.")
    gross_pay: str = Field(default="0.00", description="Gross pay.")
    net_pay: str = Field(default="0.00", description="Net pay; must be >= 0.")
    taxable_wages: str = Field(default="0.00", description="Taxable wage base before deductions.")
    federal_taxable: str = Field(default="0.00", description="Federal income-tax base.")
    fica_taxable: str = Field(default="0.00", description="FICA base.")
    employee_taxes: List[TaxLine] = Field(default_factory=list, description="Employee taxes.")
    employer_taxes: List[TaxLine] = Field(default_factory=list, description="Employer taxes.")
    deductions: List[PayslipDeductionLine] = Field(default_factory=list, description="Deductions.")
    garnishments: List[PayslipGarnishmentLine] = Field(default_factory=list, description="Garnishments.")
    reimbursements: str = Field(default="0.00", description="Non-taxable reimbursements.")
    imputed_pay: str = Field(default="0.00", description="Taxable imputed income.")
    check_amount: str = Field(default="0.00", description="Net pay issued by check.")
    payment_method: str = Field(default="direct_deposit", description="Disbursement method.")
    garnishment_clamped: bool = Field(default=False, description="Whether a garnishment was clamped to its cap.")
    ytd: YtdBlock = Field(default_factory=YtdBlock, description="W-2 aligned year-to-date block.")


class PayRun(BaseModel):
    """Aggregate root and state machine for a payroll."""
    payroll_uuid: str = Field(default="", description="Pay run key.")
    company_uuid: str = Field(default="", description="Owning company.")
    status: str = Field(default="draft", description="draft, calculated, approved, submitted, processed, failed or voided.")
    processed: bool = Field(default=False, description="True once successfully processed.")
    processed_date: Optional[str] = Field(default=None, description="Date the run processed.")
    calculated_at: Optional[str] = Field(default=None, description="Timestamp of the last valid calculation.")
    off_cycle: bool = Field(default=False, description="Whether this is an off-cycle run.")
    off_cycle_reason: Optional[str] = Field(default=None, description="Gusto off-cycle reason enum.")
    final_termination_payroll: bool = Field(default=False, description="Marks final pay at termination.")
    withholding_pay_period: Optional[str] = Field(default=None, description="Withholding table period for off-cycle runs.")
    skip_regular_deductions: bool = Field(default=False, description="Blocks regular deductions on off-cycle runs.")
    fixed_withholding_rate: bool = Field(default=False, description="Withhold at the 22 percent supplemental rate.")
    pay_period: PayPeriodRef = Field(default_factory=PayPeriodRef, description="Pay period reference.")
    check_date: str = Field(default="", description="Date employees are paid.")
    payroll_deadline: str = Field(default="", description="Deadline to run the payroll for on-time payment.")
    payroll_status_meta: PayrollStatusMeta = Field(default_factory=PayrollStatusMeta, description="Timing meta.")
    payroll_late: bool = Field(default=False, description="expected_check_date > initial_check_date.")
    totals: PayrollTotals = Field(default_factory=PayrollTotals, description="Gross-to-net totals.")
    payroll_taxes: List[TaxLine] = Field(default_factory=list, description="Tax lines when include=payroll_taxes.")
    employee_uuids: List[str] = Field(default_factory=list, description="Employees in the run.")
    excluded_employee_uuids: List[str] = Field(default_factory=list, description="Employees excluded from the run.")
    submission_blockers: List[Blocker] = Field(default_factory=list, description="Submission blockers.")
    credit_blockers: List[Blocker] = Field(default_factory=list, description="Credit blockers.")
    processing_request: Optional[ProcessingRequest] = Field(default=None, description="Asynchronous processing sub-state.")
    payment_speed_changed: Optional[PaymentSpeedChanged] = Field(default=None, description="Payment-speed driven check-date move.")
    tax_liabilities_to_accrue: List[TaxLiability] = Field(default_factory=list, description="Accrued liabilities preview.")
    deadlines_created: List[Deadline] = Field(default_factory=list, description="Deadlines created by the run.")
    approved_totals: Optional[PayrollTotals] = Field(default=None, description="Totals snapshot taken at approval.")
    approver_note: Optional[str] = Field(default=None, description="Approver note.")
    created_at: str = Field(default="", description="Creation timestamp.")


class LedgerEvent(BaseModel):
    """Append-only audit trail entry."""
    event_id: str = Field(default="", description="Event key.")
    pay_run_uuid: str = Field(default="", description="Related pay run.")
    liability_ids: List[str] = Field(default_factory=list, description="Related liabilities.")
    type: str = Field(default="", description="Closed event type.")
    origin: str = Field(default="desk", description="desk, bureau_engine, irs_eftps, state_agency or odfi.")
    created_at: str = Field(default="", description="Event timestamp.")
    payload_ref: str = Field(default="", description="Reference to the payload that caused the event.")


class WageBaseYtd(BaseModel):
    """Year-to-date wage-base tracking for capped taxes."""
    futa_wages: str = Field(default="0.00", description="FUTA wage base used this year.")
    sui_wages_by_state: Dict[str, str] = Field(default_factory=dict, description="SUI wage base used per state.")


class W2Batch(BaseModel):
    """Annual information-return batch."""
    batch_id: str = Field(default="", description="Batch key.")
    tax_year: int = Field(default=2026, ge=2000, description="Tax year reported.")
    form_type: str = Field(default="w2_w3", description="w2_w3 or 1099_nec_1096.")
    employee_uuids: List[str] = Field(default_factory=list, description="Employees included.")
    form_count: int = Field(default=0, ge=0, description="Number of forms.")
    total_box1_wages: str = Field(default="0.00", description="Total Box 1 wages.")
    total_box2_withheld: str = Field(default="0.00", description="Total Box 2 federal income tax withheld.")
    status: str = Field(default="submitted", description="Batch status.")
    due_date: str = Field(default="", description="Statutory due date.")
    paperless_delivery_consent: bool = Field(default=True, description="Employee paperless consent on file.")


class ReferenceTable(BaseModel):
    """Shipped controlled-vocabulary table."""
    table: str = Field(default="", description="Table name.")
    total_results: int = Field(default=0, ge=0, description="Number of rows.")
    items: List[Dict[str, Union[str, int, float, bool]]] = Field(default_factory=list, description="Table rows.")


# ---------------------------------------------------------------------------
# shipped reference tables
# ---------------------------------------------------------------------------

def _build_reference_tables() -> Dict[str, dict]:
    tables: Dict[str, dict] = {}

    def add(name: str, rows: List[Dict[str, Union[str, int, float, bool]]]) -> None:
        tables[name] = {"table": name, "total_results": len(rows), "items": rows}

    add("earning_types", [
        {"key": k, "label": lbl, "hourly_input": h, "notes": n} for (k, lbl, h, n) in EARNING_TYPES
    ])
    add("deduction_types", [
        {"key": k, "pretax": p, "fica_exempt": f, "employer_contribution_allowed": e, "label": lbl}
        for (k, p, f, e, lbl) in DEDUCTION_TYPES
    ])
    add("garnishment_types", [
        {"key": k, "default_cap_basis": d, "allowed_cap_basis": "|".join(a), "source": USC_1673}
        for (k, d, a) in GARNISHMENT_TYPES
    ])
    add("state_tax_profiles", [
        {"state": s, "sui_wage_base": base, "rate_min": lo, "rate_max": hi,
         "employee_rate": (emp if emp is not None else 0.0)}
        for (s, (base, lo, hi, emp)) in sorted(STATE_TAX_PROFILES.items())
    ])
    add("filing_types", [
        {"key": k, "jurisdiction": j, "rhythm": r, "due_rule": d, "source": src}
        for (k, j, r, d, src) in FILING_TYPES
    ])
    add("policy_windows", [
        {"key": "payment_speed_four_day_cutoff_days", "value": 4, "source": GUSTO_PROC},
        {"key": "two_day_cutoff_days", "value": 2, "source": GUSTO_PROC},
        {"key": "fast_ach_cutoff_days", "value": 1, "source": GUSTO_PROC},
        {"key": "same_day_cutoff_hour", "value": "11:00", "source": GUSTO_PROC},
        {"key": "monthly_deposit_day", "value": 15, "source": IRS_DUE_DATES},
        {"key": "semiweekly_deposit_wed_fri_offset_days", "value": "wed=7,thu=6,fri=5", "source": IRS_DUE_DATES},
        {"key": "semiweekly_deposit_sat_tue_offset_days", "value": 5, "source": IRS_DUE_DATES},
        {"key": "next_day_deposit_threshold", "value": 100000, "source": IRS_DUE_DATES},
        {"key": "futa_deposit_threshold", "value": 500, "source": IRS_DUE_DATES},
        {"key": "filing_extension_days_timely_deposit", "value": 10, "source": IRS_DUE_DATES},
        {"key": "final_pay_ca_discharge_hours", "value": 0, "source": CA_PAYDAYS},
        {"key": "final_pay_ca_quit_no_notice_hours", "value": 72, "source": CA_PAYDAYS},
    ])
    add("withholding_pay_periods", [{"key": k} for k in WITHHOLDING_PAY_PERIODS])
    add("off_cycle_reasons", [{"key": k} for k in OFF_CYCLE_REASONS])
    add("deadline_categories", [
        {"category": c, "basis_field": b, "offset": o, "consequence": cons, "source": src}
        for (c, b, o, cons, src) in DEADLINE_CATEGORIES
    ])
    add("ach_sec_codes", [
        {"key": k, "description": d, "usage": u} for (k, d, u) in ACH_SEC_CODES
    ])
    add("ach_transaction_codes", [
        {"code": c, "description": d} for (c, d) in ACH_TRANSACTION_CODES
    ])
    add("payroll_blocker_types", [
        {"blocker_type": t, "blocker_name": n, "status_enum": s, "unblock_options": o}
        for (t, n, s, o) in PAYROLL_BLOCKER_TYPES
    ])
    add("w2_boxes", [{"box": b, "label": l} for (b, l) in W2_BOXES])
    add("state_final_pay_rules", [
        {"state": s, "deadline_hours": h, "statute": st, "source": src}
        for (s, (st, h, src)) in sorted(STATE_FINAL_PAY_RULES.items())
    ])
    return tables


# ---------------------------------------------------------------------------
# default seeded desk (used when config omits a section)
# ---------------------------------------------------------------------------

def _seed_company() -> dict:
    return {
        "company_uuid": "1a2b3c4d-5e6f-7081-92a3-b4c5d6e7f801",
        "legal_name": "Northwind Analytics LLC",
        "ein": "12-3456789",
        "entity_type": "llc",
        "filing_address": {
            "street": "1 Harbor Way", "city": "Oakland", "state": "CA",
            "postal_code": "94607", "country": "US",
        },
        "primary_state": "CA",
        "depositor_schedule": "semiweekly",
        "depositor_schedule_effective_year": 2026,
        "futa_rate_effective": 0.006,
        "funding_account": {
            "bank_name": "Pacific Union Bank", "routing_number": "121000248",
            "account_number_masked": "000123456789", "account_type": "checking",
            "verified_at": "2025-01-04",
        },
        "payment_speed": "four_day",
        "third_party_designee": None,
        "policy_windows": {},
        "today": "2026-06-30",
    }


def _seed_locations() -> Dict[str, dict]:
    return {
        "LOC-CA": {
            "location_id": "LOC-CA", "state": "CA", "city": "Oakland", "postal_code": "94607",
            "sui_account_number": "CA-1234567", "sui_rate_effective": 0.0326,
            "sui_wage_base": 7000.0, "sdi_employee_rate": 0.012, "local_tax_code": None,
            "reciprocity_state": None,
        },
        "LOC-TX": {
            "location_id": "LOC-TX", "state": "TX", "city": "Austin", "postal_code": "78701",
            "sui_account_number": "TX-7654321", "sui_rate_effective": 0.0067,
            "sui_wage_base": 9000.0, "sdi_employee_rate": None, "local_tax_code": None,
            "reciprocity_state": None,
        },
        "LOC-NY": {
            "location_id": "LOC-NY", "state": "NY", "city": "New York", "postal_code": "10007",
            "sui_account_number": "NY-2468135", "sui_rate_effective": 0.026,
            "sui_wage_base": 17600.0, "sdi_employee_rate": 0.005, "local_tax_code": None,
            "reciprocity_state": None,
        },
    }


_SEED_EMPLOYEES = [
    ("emp_00001", "701984", "Dwight", "Schrute", "4821", "LOC-CA", "CA", "non_exempt", "hourly", "2023-04-03", None, "active"),
    ("emp_00002", "702115", "Pam", "Beesly", "7733", "LOC-TX", "TX", "exempt", "salary", "2022-08-15", None, "active"),
    ("emp_00003", "703388", "Oscar", "Martinez", "2094", "LOC-NY", "NJ", "non_exempt", "hourly", "2024-02-05", None, "active"),
    ("emp_00004", "704010", "Toby", "Flenderson", "5510", "LOC-CA", "CA", "exempt", "salary", "2021-01-11", "2026-06-26", "terminated"),
]


def _seed_employees() -> Dict[str, dict]:
    out = {}
    for (uid, eid, fn, ln, ssn, loc, res, flsa, pay, hire, term, status) in _SEED_EMPLOYEES:
        out[uid] = {
            "employee_uuid": uid, "employee_id": eid, "first_name": fn, "last_name": ln,
            "ssn_last_four": ssn, "work_location_id": loc, "residence_state": res,
            "flsa_status": flsa, "pay_type": pay, "pay_group": "default",
            "hire_date": hire, "termination_date": term, "status": status,
            "payment_method": "direct_deposit",
        }
    return out


def _seed_compensations() -> Dict[str, dict]:
    return {
        "cmp_00001": {"compensation_uuid": "cmp_00001", "employee_uuid": "emp_00001", "rate": "32.50", "rate_type": "hourly", "payment_unit": "Hour", "effective_date": "2026-01-01", "flsa_status": "non_exempt", "change_reason": "merit"},
        "cmp_00002": {"compensation_uuid": "cmp_00002", "employee_uuid": "emp_00002", "rate": "96000.00", "rate_type": "annual", "payment_unit": "Year", "effective_date": "2026-01-01", "flsa_status": "exempt", "change_reason": "promotion"},
        "cmp_00003": {"compensation_uuid": "cmp_00003", "employee_uuid": "emp_00003", "rate": "28.00", "rate_type": "hourly", "payment_unit": "Hour", "effective_date": "2026-01-01", "flsa_status": "non_exempt", "change_reason": "merit"},
        "cmp_00004": {"compensation_uuid": "cmp_00004", "employee_uuid": "emp_00004", "rate": "84000.00", "rate_type": "annual", "payment_unit": "Year", "effective_date": "2026-01-01", "flsa_status": "exempt", "change_reason": "merit"},
    }


def _seed_bank_accounts() -> Dict[str, dict]:
    return {
        "ba_00001": {"bank_account_uuid": "ba_00001", "employee_uuid": "emp_00001", "routing_number": "121000248", "account_number_masked": "000123456789", "account_type": "checking", "allocation_type": "remainder", "allocation_value": "", "priority": 1, "payout_status": "active"},
        "ba_00002": {"bank_account_uuid": "ba_00002", "employee_uuid": "emp_00002", "routing_number": "021000021", "account_number_masked": "987654321", "account_type": "checking", "allocation_type": "remainder", "allocation_value": "", "priority": 1, "payout_status": "active"},
        "ba_00003": {"bank_account_uuid": "ba_00003", "employee_uuid": "emp_00003", "routing_number": "111000025", "account_number_masked": "555444333", "account_type": "savings", "allocation_type": "remainder", "allocation_value": "", "priority": 1, "payout_status": "active"},
    }


def _seed_federal_elections() -> Dict[str, dict]:
    return {
        "emp_00001": {"employee_uuid": "emp_00001", "w4_version": "2020_or_later", "filing_status": "married_filing_jointly", "step2_checkbox": True, "step3_dependents_amount": "2000.00", "step4a_other_income": "0.00", "step4b_deductions": "0.00", "step4c_extra_withholding": "0.00", "exempt": False, "nonresident_alien": False, "lock_in_letter": False, "effective_date": "2026-01-01"},
        "emp_00002": {"employee_uuid": "emp_00002", "w4_version": "2020_or_later", "filing_status": "married_filing_jointly", "step2_checkbox": False, "step3_dependents_amount": "0.00", "step4a_other_income": "0.00", "step4b_deductions": "0.00", "step4c_extra_withholding": "0.00", "exempt": False, "nonresident_alien": False, "lock_in_letter": False, "effective_date": "2026-01-01"},
        "emp_00003": {"employee_uuid": "emp_00003", "w4_version": "2020_or_later", "filing_status": "single_or_mfs", "step2_checkbox": False, "step3_dependents_amount": "0.00", "step4a_other_income": "0.00", "step4b_deductions": "0.00", "step4c_extra_withholding": "0.00", "exempt": False, "nonresident_alien": False, "lock_in_letter": False, "effective_date": "2026-01-01"},
    }


def _seed_state_elections() -> Dict[str, dict]:
    return {
        "emp_00001:CA": {"employee_uuid": "emp_00001", "state": "CA", "state_form": "CA_DE-4", "resident_state": "CA", "filing_status": "married", "allowances": 2, "additional_withholding": "0.00", "exempt": False, "reciprocity_certificate_on_file": False, "effective_date": "2026-01-01"},
        "emp_00003:NY": {"employee_uuid": "emp_00003", "state": "NY", "state_form": "NY_IT-2104", "resident_state": "NJ", "filing_status": "single", "allowances": 1, "additional_withholding": "0.00", "exempt": False, "reciprocity_certificate_on_file": False, "effective_date": "2026-01-01"},
    }


def _seed_deductions() -> Dict[str, dict]:
    return {
        "ded_00001": {"deduction_uuid": "ded_00001", "employee_uuid": "emp_00001", "deduction_type": "401k_pretax", "amount": "100.00", "percent": None, "basis": "gross", "pretax": True, "fica_exempt": False, "employer_contribution": "50.00", "annual_goal": None, "effective_date": "2026-01-01", "end_date": None},
        "ded_00002": {"deduction_uuid": "ded_00002", "employee_uuid": "emp_00002", "deduction_type": "medical_section125", "amount": "75.00", "percent": None, "basis": "gross", "pretax": True, "fica_exempt": True, "employer_contribution": "25.00", "annual_goal": None, "effective_date": "2026-01-01", "end_date": None},
    }


def _seed_garnishments() -> Dict[str, dict]:
    return {
        "gar_00001": {"garnishment_uuid": "gar_00001", "employee_uuid": "emp_00001", "garnishment_type": "child_support_ivd", "case_number": "1234567", "issuing_agency": "CA DCSS", "payee_name": "CA DCSS", "remittance_address": "PO Box 989067, West Sacramento CA 95798", "amount": "322.30", "percent_of_disposable": None, "cap_basis": "support_50", "cap_applied": "support_50", "arrears_amount": "0.00", "start_date": "2026-01-01", "end_date": None, "total_withholding_status": "active"},
    }


def _seed_pay_schedules() -> Dict[str, dict]:
    return {
        "PS-DEFAULT": {"pay_schedule_uuid": "PS-DEFAULT", "frequency": "biweekly", "anchor_date": "2025-12-29", "check_date_offset_days": 5, "pay_group": "default"},
    }


def _seed_pay_periods() -> Dict[str, dict]:
    return {
        "PP-2025-12-01": {"pay_period_id": "PP-2025-12-01", "pay_schedule_uuid": "PS-DEFAULT", "start_date": "2025-12-01", "end_date": "2025-12-14", "check_date": "2025-12-19", "deadline_at": "2025-12-15T23:00:00Z", "status": "closed"},
        "PP-2026-06-01": {"pay_period_id": "PP-2026-06-01", "pay_schedule_uuid": "PS-DEFAULT", "start_date": "2026-06-01", "end_date": "2026-06-14", "check_date": "2026-06-19", "deadline_at": "2026-06-15T23:00:00Z", "status": "closed"},
        "PP-2026-06-15": {"pay_period_id": "PP-2026-06-15", "pay_schedule_uuid": "PS-DEFAULT", "start_date": "2026-06-15", "end_date": "2026-06-28", "check_date": "2026-07-03", "deadline_at": "2026-06-29T23:00:00Z", "status": "closed"},
        "PP-2026-06-29": {"pay_period_id": "PP-2026-06-29", "pay_schedule_uuid": "PS-DEFAULT", "start_date": "2026-06-29", "end_date": "2026-07-12", "check_date": "2026-07-17", "deadline_at": "2026-07-13T23:00:00Z", "status": "open"},
    }


_SEED_PAY_SPECS = [
    {
        "employee_uuid": "emp_00001", "gross": 2600.00, "hours": 80.0, "ot_hours": 0.0, "pto_hours": 0.0,
        "fit": 180.00, "ss": 161.20, "med": 37.70, "sit": 130.00, "sdi": 31.20, "local": 0.0,
        "sit_jur": "state_CA_withholding", "sdi_jur": "state_CA_sdi",
        "ded": [("401k_pretax", 100.00, 50.00, True)],
        "gar": [("gar_00001", 322.30, "CA DCSS - Case 1234567", "support_50")],
        "emp_ss": 161.20, "emp_med": 37.70, "futa": 15.60, "sui_jur": "state_CA_sui", "sui": 84.76,
        "reimb": 0.00,
    },
    {
        "employee_uuid": "emp_00002", "gross": 3692.31, "hours": 80.0, "ot_hours": 0.0, "pto_hours": 0.0,
        "fit": 400.00, "ss": 228.92, "med": 53.54, "sit": 0.00, "sdi": 0.0, "local": 0.0,
        "sit_jur": "", "sdi_jur": "",
        "ded": [("medical_section125", 75.00, 25.00, True)],
        "gar": [],
        "emp_ss": 228.92, "emp_med": 53.54, "futa": 22.15, "sui_jur": "state_TX_sui", "sui": 24.74,
        "reimb": 0.00,
    },
    {
        "employee_uuid": "emp_00003", "gross": 2240.00, "hours": 80.0, "ot_hours": 0.0, "pto_hours": 0.0,
        "fit": 150.00, "ss": 138.88, "med": 32.48, "sit": 120.00, "sdi": 11.20, "local": 0.0,
        "sit_jur": "state_NY_withholding", "sdi_jur": "state_NY_sdi",
        "ded": [],
        "gar": [],
        "emp_ss": 138.88, "emp_med": 32.48, "futa": 13.44, "sui_jur": "state_NY_sui", "sui": 58.24,
        "reimb": 0.00,
    },
]


def _seed_payslip(ps_uuid: str, run_uuid: str, spec: dict, check_date: str) -> dict:
    emp_taxes = spec["fit"] + spec["ss"] + spec["med"] + spec["sit"] + spec["sdi"] + spec["local"]
    ded_total = sum(d[1] for d in spec["ded"])
    gar_total = sum(g[1] for g in spec["gar"])
    net = spec["gross"] - emp_taxes - ded_total - gar_total + spec["reimb"]
    emp_tax_lines = [
        {"name": "federal_income_tax", "jurisdiction": "federal_941", "amount": _money(spec["fit"]), "employer": False},
        {"name": "social_security", "jurisdiction": "federal_941", "amount": _money(spec["ss"]), "employer": False},
        {"name": "medicare", "jurisdiction": "federal_941", "amount": _money(spec["med"]), "employer": False},
    ]
    if spec["sit"]:
        emp_tax_lines.append({"name": "state_income_tax", "jurisdiction": spec["sit_jur"], "amount": _money(spec["sit"]), "employer": False})
    if spec["sdi"]:
        emp_tax_lines.append({"name": "state_sdi", "jurisdiction": spec["sdi_jur"], "amount": _money(spec["sdi"]), "employer": False})
    emp_tax_lines.append({"name": "futa", "jurisdiction": "federal_futa", "amount": _money(spec["futa"]), "employer": True})
    emp_tax_lines.append({"name": "sui", "jurisdiction": spec["sui_jur"], "amount": _money(spec["sui"]), "employer": True})
    emp_tax_lines.append({"name": "social_security", "jurisdiction": "federal_941", "amount": _money(spec["emp_ss"]), "employer": True})
    emp_tax_lines.append({"name": "medicare", "jurisdiction": "federal_941", "amount": _money(spec["emp_med"]), "employer": True})
    return {
        "payslip_uuid": ps_uuid,
        "pay_run_uuid": run_uuid,
        "employee_uuid": spec["employee_uuid"],
        "employee_id": "",
        "hours": spec["hours"], "overtime_hours": spec["ot_hours"], "pto_hours": spec["pto_hours"],
        "gross_pay": _money(spec["gross"]), "net_pay": _money(net),
        "taxable_wages": _money(spec["gross"]),
        "federal_taxable": _money(spec["gross"] - ded_total),
        "fica_taxable": _money(spec["gross"] - ded_total),
        "employee_taxes": [t for t in emp_tax_lines if not t["employer"]],
        "employer_taxes": [t for t in emp_tax_lines if t["employer"]],
        "deductions": [
            {"deduction_type": d[0], "employee_amount": _money(d[1]), "employer_amount": _money(d[2]), "pretax": d[3]}
            for d in spec["ded"]
        ],
        "garnishments": [
            {"garnishment_uuid": g[0], "amount": _money(g[1]), "remitted_to": g[2], "cap_applied": g[3]}
            for g in spec["gar"]
        ],
        "reimbursements": _money(spec["reimb"]),
        "imputed_pay": "0.00",
        "check_amount": "0.00",
        "payment_method": "direct_deposit",
        "garnishment_clamped": False,
        "ytd": {
            "box1_wages": _money(spec["gross"]),
            "box2_fed_income_tax": _money(spec["fit"]),
            "box3_ss_wages": _money(spec["gross"]),
            "box4_ss_tax": _money(spec["ss"]),
            "box5_medicare_wages": _money(spec["gross"]),
            "box6_medicare_tax": _money(spec["med"]),
            "additional_medicare_wages": "0.00",
        },
    }


def _seed_pay_runs() -> Dict[str, dict]:
    out = {}
    for (uid, start, end, check, created) in [
        ("payrun_00001", "2025-12-01", "2025-12-14", "2025-12-19", "2025-12-15T18:05:00Z"),
        ("payrun_00002", "2026-06-01", "2026-06-14", "2026-06-19", "2026-06-15T18:05:00Z"),
    ]:
        totals = _seed_run_totals()
        out[uid] = {
            "payroll_uuid": uid,
            "company_uuid": "1a2b3c4d-5e6f-7081-92a3-b4c5d6e7f801",
            "status": "processed", "processed": True, "processed_date": check,
            "calculated_at": created, "off_cycle": False,
            "pay_period": {"start_date": start, "end_date": end, "pay_schedule_uuid": "PS-DEFAULT"},
            "check_date": check, "payroll_deadline": f"{_add_days(check, -5)}T23:00:00Z",
            "payroll_status_meta": {
                "cancellable": False, "expected_check_date": check, "initial_check_date": check,
                "expected_debit_time": f"{_add_days(check, -5)}T23:00:00Z", "payroll_late": False,
                "initial_debit_cutoff_time": f"{_add_days(check, -5)}T23:00:00Z",
            },
            "payroll_late": False,
            "totals": totals,
            "employee_uuids": ["emp_00001", "emp_00002", "emp_00003"],
            "excluded_employee_uuids": [],
            "submission_blockers": [], "credit_blockers": [],
            "processing_request": {"status": "submit_success", "errors": []},
            "payment_speed_changed": None,
            "tax_liabilities_to_accrue": [], "deadlines_created": [],
            "approved_totals": totals, "approver_note": "seeded",
            "created_at": created,
        }
    return out


def _seed_run_totals() -> dict:
    emp_taxes = 0.0
    er_taxes = 0.0
    gross = 0.0
    net = 0.0
    ded = 0.0
    benefits = 0.0
    child = 0.0
    for spec in _SEED_PAY_SPECS:
        emp_taxes += spec["fit"] + spec["ss"] + spec["med"] + spec["sit"] + spec["sdi"] + spec["local"]
        er_taxes += spec["emp_ss"] + spec["emp_med"] + spec["futa"] + spec["sui"]
        gross += spec["gross"]
        ded += sum(d[1] for d in spec["ded"])
        benefits += sum(d[2] for d in spec["ded"])
        for g in spec["gar"]:
            child += g[1]
        net += spec["gross"] - (spec["fit"] + spec["ss"] + spec["med"] + spec["sit"] + spec["sdi"] + spec["local"]) - sum(d[1] for d in spec["ded"]) - sum(g[1] for g in spec["gar"])
    net_pay_debit = net + child
    tax_debit = emp_taxes + er_taxes
    return {
        "gross_pay": _money(gross), "net_pay": _money(net),
        "employee_taxes": _money(emp_taxes), "employer_taxes": _money(er_taxes),
        "benefits": _money(benefits), "employee_benefits_deductions": _money(ded),
        "reimbursements": "0.00", "imputed_pay": "0.00", "check_amount": "0.00",
        "child_support_debit": _money(child), "net_pay_debit": _money(net_pay_debit),
        "tax_debit": _money(tax_debit), "reimbursement_debit": "0.00",
        "company_debit": _money(net_pay_debit + tax_debit),
    }


def _seed_payslips() -> Dict[str, dict]:
    out = {}
    n = 1
    for run_uuid, check in (("payrun_00001", "2025-12-19"), ("payrun_00002", "2026-06-19")):
        for spec in _SEED_PAY_SPECS:
            ps_uuid = f"ps_{n:05d}"
            slip = _seed_payslip(ps_uuid, run_uuid, spec, check)
            slip["employee_id"] = dict((e[0], e[1]) for e in _SEED_EMPLOYEES)[spec["employee_uuid"]]
            out[ps_uuid] = slip
            n += 1
    return out


def _seed_liabilities() -> Dict[str, dict]:
    rows = [
        ("liab_00001", "federal_941", "federal_income_tax", "730.00", "2026-06-19", "2026-06-24", "semiweekly_wed_fri", "deposited"),
        ("liab_00002", "federal_941", "social_security", "1058.00", "2026-06-19", "2026-06-24", "semiweekly_wed_fri", "deposited"),
        ("liab_00003", "federal_941", "medicare", "247.44", "2026-06-19", "2026-06-24", "semiweekly_wed_fri", "accrued"),
        ("liab_00004", "federal_futa", "futa", "51.19", "2026-06-19", "2026-07-31", "futa_quarterly_500_threshold", "accrued"),
        ("liab_00005", "state_CA_withholding", "state_income_tax", "130.00", "2026-06-19", "2026-07-31", "state_quarterly", "deposited"),
        ("liab_00006", "state_CA_sui", "sui", "84.76", "2026-06-19", "2026-07-31", "state_quarterly", "accrued"),
        ("liab_00007", "state_CA_sdi", "sdi", "31.20", "2026-06-19", "2026-07-31", "state_quarterly", "accrued"),
        ("liab_00008", "state_NY_withholding", "state_income_tax", "120.00", "2026-06-19", "2026-07-31", "state_quarterly", "accrued"),
        ("liab_00009", "state_NY_sui", "sui", "58.24", "2026-06-19", "2026-07-31", "state_quarterly", "accrued"),
        ("liab_00010", "state_TX_sui", "sui", "24.74", "2026-06-19", "2026-07-31", "state_quarterly", "accrued"),
    ]
    out = {}
    for (lid, jur, tt, amt, pay, due, rule, status) in rows:
        out[lid] = {
            "liability_id": lid, "pay_run_uuid": "payrun_00002", "jurisdiction": jur,
            "tax_type": tt, "period_start": "2026-06-01", "period_end": "2026-06-14",
            "payment_date": pay, "amount": amt, "depositor_schedule": "semiweekly",
            "due_date": due, "rule_applied": rule, "status": status,
            "day_accumulated_total": "2035.44" if jur == "federal_941" else amt,
        }
    return out


def _seed_deposits() -> Dict[str, dict]:
    return {
        "dep_00001": {
            "deposit_id": "dep_00001",
            "liability_ids": ["liab_00001", "liab_00002", "liab_00005"],
            "jurisdiction": "federal_941", "amount": "1918.00", "method": "eftps",
            "tax_period_end": "2026-06-14", "ein": "12-3456789",
            "scheduled_date": "2026-06-22", "settled_date": "2026-06-22",
            "confirmation_number": "EFT-00000001", "status": "settled", "late": False,
        },
    }


def _seed_filings() -> Dict[str, dict]:
    rows = [
        ("filing_2025_940", "form_940", "federal", 2025, "2025", "2026-01-31", "2026-02-10", "filed"),
        ("filing_2025_w2", "form_w2_w3", "SSA", 2025, "2025", "2026-01-31", None, "filed"),
        ("filing_2026Q1_941", "form_941", "federal", 2026, "2026Q1", "2026-04-30", "2026-05-10", "filed"),
        ("filing_2026Q2_941", "form_941", "federal", 2026, "2026Q2", "2026-07-31", "2026-08-10", "open"),
        ("filing_2026Q2_ca_de9", "state_ui_quarterly", "state_CA", 2026, "2026Q2", "2026-07-31", None, "open"),
        ("filing_2026Q2_ny_nys45", "state_withholding_quarterly", "state_NY", 2026, "2026Q2", "2026-07-31", None, "open"),
        ("filing_2026_1099nec", "form_1099_nec_1096", "federal", 2026, "2026", "2027-01-31", None, "open"),
    ]
    out = {}
    for (fid, ft, jur, ty, period, due, ext, status) in rows:
        out[fid] = {
            "filing_id": fid, "form_type": ft, "jurisdiction": jur, "tax_year": ty,
            "period": period, "due_date": due, "extended_due_date": ext, "status": status,
            "total_tax_liability": "0.00" if status != "filed" else "2450.00",
            "total_deposits": "0.00" if status != "filed" else "2450.00",
            "balance_due": "0.00", "filed_at": None, "confirmation_number": None,
            "attachments": [],
        }
    return out


def _seed_funding_files() -> Dict[str, dict]:
    company_name = "NORTHWIND ANALYTICS LLC"
    origin = "121000358"
    dest = "121000248"
    batches = [
        {
            "service_class_code": "225", "company_name": company_name,
            "company_identification": "1234567890", "sec_code": "CCD",
            "company_entry_description": "PAYROLL", "effective_entry_date": "260619",
            "originating_dfi_identification": origin[:8], "batch_number": 1,
            "entries": [{
                "transaction_code": "27", "receiving_dfi_identification": dest[:8],
                "check_digit": dest[8], "dfi_account_number": "000123456789",
                "amount": "9228.91", "identification_number": "NORTHWIND",
                "receiving_name": company_name, "addenda_indicator": "0",
                "trace_number": f"{origin[:8]}0000001",
            }],
            "batch_control": {"entry_addenda_count": 1, "entry_hash": dest[:8],
                              "total_debit_entry_dollar_amount": "9228.91",
                              "total_credit_entry_dollar_amount": "0.00"},
        },
        {
            "service_class_code": "220", "company_name": company_name,
            "company_identification": "1234567890", "sec_code": "PPD",
            "company_entry_description": "PAYROLL", "effective_entry_date": "260619",
            "originating_dfi_identification": origin[:8], "batch_number": 2,
            "entries": [
                {"transaction_code": "22", "receiving_dfi_identification": "12100024",
                 "check_digit": "8", "dfi_account_number": "000123456789",
                 "amount": "1637.60", "identification_number": "701984",
                 "receiving_name": "SCHRUTE DWIGHT", "addenda_indicator": "0",
                 "trace_number": f"{origin[:8]}0000002"},
                {"transaction_code": "22", "receiving_dfi_identification": "02100002",
                 "check_digit": "1", "dfi_account_number": "987654321",
                 "amount": "2934.85", "identification_number": "702115",
                 "receiving_name": "BEESLY PAM", "addenda_indicator": "0",
                 "trace_number": f"{origin[:8]}0000003"},
                {"transaction_code": "32", "receiving_dfi_identification": "11100002",
                 "check_digit": "5", "dfi_account_number": "555444333",
                 "amount": "1787.44", "identification_number": "703388",
                 "receiving_name": "MARTINEZ OSCAR", "addenda_indicator": "0",
                 "trace_number": f"{origin[:8]}0000004"},
            ],
            "batch_control": {"entry_addenda_count": 3, "entry_hash": "25300028",
                              "total_debit_entry_dollar_amount": "0.00",
                              "total_credit_entry_dollar_amount": "6359.89"},
        },
    ]
    ff = {
        "funding_file_id": "ff_00001", "pay_run_uuid": "payrun_00002",
        "file_creation_date": "260615", "file_creation_time": "1805",
        "immediate_destination": " " + dest, "immediate_origin": " " + origin,
        "file_id_modifier": "A", "record_size": "094", "blocking_factor": "10",
        "format_code": "1", "batches": batches,
        "entries": [e for b in batches for e in b["entries"]],
        "file_control": {
            "batch_count": 2,
            "block_count": 1,
            "entry_addenda_count": 4,
            "entry_hash": "37400036",
            "total_debit_entry_dollar_amount": "9228.91",
            "total_credit_entry_dollar_amount": "6359.89",
        },
    }
    ff["raw_records"] = _ach_raw_records(ff)
    return {"ff_00001": ff}


def _ach_raw_records(ff: dict) -> List[str]:
    def pad(s: str, n: int) -> str:
        return str(s)[:n].ljust(n)

    records: List[str] = []
    header = (
        "1" + "01" + pad(ff.get("immediate_destination", ""), 10)
        + pad(ff.get("immediate_origin", ""), 10)
        + pad(ff.get("file_creation_date", ""), 6) + pad(ff.get("file_creation_time", ""), 4)
        + pad(ff.get("file_id_modifier", "A"), 1) + "094" + "10" + "1"
        + pad(ff.get("company_name", ""), 23) + pad("PAYROLL DESK", 23) + pad("", 8)
    )
    records.append(header)
    for batch in ff.get("batches", []):
        records.append(
            "5" + pad(batch.get("service_class_code", "220"), 3)
            + pad(batch.get("company_name", ""), 16) + pad("", 20)
            + pad(batch.get("company_identification", ""), 10)
            + pad(batch.get("sec_code", "PPD"), 3)
            + pad(batch.get("company_entry_description", "PAYROLL"), 10)
            + pad(batch.get("effective_entry_date", ""), 6)
            + pad(batch.get("effective_entry_date", ""), 6) + "   " + "1"
            + pad(batch.get("originating_dfi_identification", ""), 8)
            + f"{int(batch.get('batch_number', 1)):07d}"
        )
        for e in batch.get("entries", []):
            records.append(
                "6" + pad(e.get("transaction_code", "22"), 2)
                + pad(e.get("receiving_dfi_identification", ""), 8)
                + pad(e.get("check_digit", "0"), 1)
                + pad(e.get("dfi_account_number", ""), 17)
                + f"{int(round(float(e.get('amount', '0')) * 100)):010d}"
                + pad(e.get("identification_number", ""), 15)
                + pad(e.get("receiving_name", ""), 22) + "  "
                + pad(e.get("addenda_indicator", "0"), 1)
                + pad(e.get("trace_number", ""), 15)
            )
        bc = batch.get("batch_control", {})
        records.append(
            "8" + pad(batch.get("service_class_code", "220"), 3)
            + f"{int(bc.get('entry_addenda_count', 0)):06d}"
            + str(bc.get("entry_hash", "0")).rjust(10, "0")[:10]
            + f"{int(round(float(bc.get('total_debit_entry_dollar_amount', '0')) * 100)):012d}"
            + f"{int(round(float(bc.get('total_credit_entry_dollar_amount', '0')) * 100)):012d}"
            + pad(batch.get("company_identification", ""), 10) + pad("", 19) + pad("", 6)
            + pad(batch.get("originating_dfi_identification", ""), 8)
            + f"{int(batch.get('batch_number', 1)):07d}"
        )
    fc = ff.get("file_control", {})
    records.append(
        "9" + f"{int(fc.get('batch_count', 0)):06d}" + f"{int(fc.get('block_count', 0)):06d}"
        + f"{int(fc.get('entry_addenda_count', 0)):08d}"
        + str(fc.get("entry_hash", "0")).rjust(10, "0")[:10]
        + f"{int(round(float(fc.get('total_debit_entry_dollar_amount', '0')) * 100)):012d}"
        + f"{int(round(float(fc.get('total_credit_entry_dollar_amount', '0')) * 100)):012d}"
        + pad("", 39)
    )
    lines = len(records)
    blocks = (lines + 9) // 10
    while len(records) < blocks * 10:
        records.append("9" * 94)
    return records


def _seed_counters() -> Dict[str, int]:
    return {
        "employee": 5, "compensation": 5, "bank_account": 4, "deduction": 3,
        "garnishment": 2, "pay_run": 3, "payslip": 7, "liability": 11,
        "deposit": 2, "funding_file": 2, "event": 1, "deadline": 1, "batch": 1,
        "confirmation": 2, "earning": 1,
    }


# ---------------------------------------------------------------------------
# main state model
# ---------------------------------------------------------------------------

class PayrollRunSettlementDeskState(BaseModel):
    """Complete desk state.

    ``validate_default`` is enabled so every ``default_factory`` is coerced into
    the declared model type instead of remaining a plain dict.
    """
    model_config = ConfigDict(validate_default=True)

    current_time: str = Field(default="2026-06-30T18:05:00Z", description="Current ISO-8601 timestamp stamped on new records.")
    company: Company = Field(default_factory=lambda: Company(**_seed_company()), description="Client employer account seed.")
    locations: Dict[str, WorkLocation] = Field(default_factory=_seed_locations, description="Work locations and state registrations.")
    employees: Dict[str, Employee] = Field(default_factory=_seed_employees, description="Payroll employee projections.")
    compensations: Dict[str, Compensation] = Field(default_factory=_seed_compensations, description="Effective-dated compensation rows.")
    bank_accounts: Dict[str, BankAccount] = Field(default_factory=_seed_bank_accounts, description="Employee direct-deposit accounts.")
    federal_tax_elections: Dict[str, FederalTaxElection] = Field(default_factory=_seed_federal_elections, description="Form W-4 elections keyed by employee.")
    state_tax_elections: Dict[str, StateTaxElection] = Field(default_factory=_seed_state_elections, description="State elections keyed by employee:state.")
    earnings: Dict[str, Earning] = Field(default_factory=dict, description="Per-run earning lines.")
    deductions: Dict[str, Deduction] = Field(default_factory=_seed_deductions, description="Recurring deductions.")
    garnishments: Dict[str, Garnishment] = Field(default_factory=_seed_garnishments, description="Court and agency withholding orders.")
    pay_schedules: Dict[str, PaySchedule] = Field(default_factory=_seed_pay_schedules, description="Pay schedules.")
    pay_periods: Dict[str, PayPeriod] = Field(default_factory=_seed_pay_periods, description="Concrete pay periods.")
    pay_runs: Dict[str, PayRun] = Field(default_factory=_seed_pay_runs, description="Pay runs.")
    payslips: Dict[str, Payslip] = Field(default_factory=_seed_payslips, description="Payslips.")
    tax_liabilities: Dict[str, TaxLiability] = Field(default_factory=_seed_liabilities, description="Tax liabilities.")
    tax_deposits: Dict[str, TaxDeposit] = Field(default_factory=_seed_deposits, description="Tax deposits.")
    tax_filings: Dict[str, TaxFiling] = Field(default_factory=_seed_filings, description="Tax filings.")
    funding_files: Dict[str, FundingFile] = Field(default_factory=_seed_funding_files, description="NACHA funding files.")
    w2_batches: Dict[str, W2Batch] = Field(default_factory=dict, description="Annual information-return batches.")
    ledger_events: Dict[str, LedgerEvent] = Field(default_factory=dict, description="Append-only audit trail.")
    deduction_ytd: Dict[str, str] = Field(default_factory=dict, description="Year-to-date amount per deduction.")
    wage_base_ytd: Dict[str, WageBaseYtd] = Field(default_factory=dict, description="Year-to-date capped wage bases per employee.")
    counters: Dict[str, int] = Field(default_factory=_seed_counters, description="Deterministic id counters.")
    reference_tables: Dict[str, ReferenceTable] = Field(default_factory=_build_reference_tables, description="Shipped controlled-vocabulary tables.")


DATABASE_SCHEMA = [
    Address, FundingAccount, ThirdPartyDesignee, PolicyWindows, Company,
    WorkLocation, Employee, Compensation, BankAccount, FederalTaxElection,
    StateTaxElection, Earning, Deduction, Garnishment, PaySchedule, PayPeriod,
    PayPeriodRef, PayrollStatusMeta, PayrollTotals, Blocker, NestedError,
    ErrorGroup, ProcessingRequest, PaymentSpeedChanged, Deadline, TaxLiability,
    TaxDeposit, TaxFiling, AchEntry, AchBatchControl, AchBatch, AchFileControl,
    FundingFile, TaxLine, PayslipDeductionLine, PayslipGarnishmentLine, YtdBlock,
    Payslip, PayRun, LedgerEvent, WageBaseYtd, W2Batch, ReferenceTable,
    PayrollRunSettlementDeskState,
]


# ---------------------------------------------------------------------------
# authoring policy
# ---------------------------------------------------------------------------

AUTHORING_POLICY = {
    "seed": [
        "/company",
        "/locations",
        "/employees",
        "/compensations",
        "/bank_accounts",
        "/federal_tax_elections",
        "/state_tax_elections",
        "/deductions",
        "/garnishments",
        "/pay_schedules",
        "/pay_periods",
        "/pay_runs",
        "/payslips",
        "/tax_liabilities",
        "/tax_deposits",
        "/tax_filings",
        "/funding_files",
        "/w2_batches",
        "/wage_base_ytd",
        "/deduction_ytd",
        "/ledger_events",
        "/current_time",
    ],
    "advance": [
        "/tax_liabilities",
        "/tax_deposits",
        "/tax_filings",
        "/funding_files",
        "/w2_batches",
        "/ledger_events",
        "/current_time",
    ],
    "protected": [
        "/company/company_uuid",
        "/company/ein",
        "/company/depositor_schedule",
        "/company/depositor_schedule_effective_year",
        "/reference_tables",
    ],
    "collections": {
        "/locations": {"key": "location_id"},
        "/employees": {"key": "employee_uuid", "counter": "/counters/employee"},
        "/compensations": {"key": "compensation_uuid", "counter": "/counters/compensation"},
        "/bank_accounts": {"key": "bank_account_uuid", "counter": "/counters/bank_account"},
        "/deductions": {"key": "deduction_uuid", "counter": "/counters/deduction"},
        "/garnishments": {"key": "garnishment_uuid", "counter": "/counters/garnishment"},
        "/pay_schedules": {"key": "pay_schedule_uuid"},
        "/pay_periods": {"key": "pay_period_id"},
        "/pay_runs": {"key": "payroll_uuid", "counter": "/counters/pay_run"},
        "/payslips": {"key": "payslip_uuid", "counter": "/counters/payslip"},
        "/tax_liabilities": {"key": "liability_id", "counter": "/counters/liability"},
        "/tax_deposits": {"key": "deposit_id", "counter": "/counters/deposit"},
        "/tax_filings": {"key": "filing_id"},
        "/funding_files": {"key": "funding_file_id", "counter": "/counters/funding_file"},
        "/w2_batches": {"key": "batch_id", "counter": "/counters/batch"},
        "/ledger_events": {"key": "event_id", "counter": "/counters/event"},
    },
}

_LEDGER_EVENT_TYPES = {
    "pay_run.created", "earnings.set", "pay_run.calculated",
    "pay_run.calculation_failed", "pay_run.approved", "pay_run.funded",
    "funding_file.generated", "pay_run.processed", "pay_run.voided",
    "off_cycle.created", "liability.accrued", "deposit.scheduled",
    "deposit.settled", "filing.filed", "w2_batch.submitted",
}

_IMMUTABLE_EMPLOYEE_FIELDS = (
    "employee_id", "first_name", "last_name", "ssn_last_four", "hire_date",
    "work_location_id", "flsa_status",
)


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Validate domain invariants for an authored Seed/Advance edit."""
    b = PayrollRunSettlementDeskState(**before) if before else PayrollRunSettlementDeskState()
    a = PayrollRunSettlementDeskState(**after) if after else PayrollRunSettlementDeskState()

    for uid, emp in a.employees.items():
        if emp.work_location_id and emp.work_location_id not in a.locations:
            raise ValueError(f"employee {uid} references unknown work_location_id {emp.work_location_id}")
    for uid, comp in a.compensations.items():
        if comp.employee_uuid not in a.employees:
            raise ValueError(f"compensation {uid} references unknown employee {comp.employee_uuid}")
    for uid, acct in a.bank_accounts.items():
        if acct.employee_uuid not in a.employees:
            raise ValueError(f"bank account {uid} references unknown employee {acct.employee_uuid}")
        if acct.routing_number and not _valid_routing(acct.routing_number):
            raise ValueError(f"bank account {uid} has an invalid ABA routing number")
    for uid, ded in a.deductions.items():
        if ded.employee_uuid not in a.employees:
            raise ValueError(f"deduction {uid} references unknown employee {ded.employee_uuid}")
        if ded.deduction_type not in DEDUCTION_ATTRS:
            raise ValueError(f"deduction {uid} has unknown deduction_type {ded.deduction_type}")
    for uid, gar in a.garnishments.items():
        if gar.employee_uuid not in a.employees:
            raise ValueError(f"garnishment {uid} references unknown employee {gar.employee_uuid}")
        if gar.garnishment_type not in GARNISHMENT_ATTRS:
            raise ValueError(f"garnishment {uid} has unknown garnishment_type {gar.garnishment_type}")
    for uid, earn in a.earnings.items():
        if earn.pay_run_uuid not in a.pay_runs:
            raise ValueError(f"earning {uid} references unknown pay run {earn.pay_run_uuid}")
        if earn.employee_uuid not in a.employees:
            raise ValueError(f"earning {uid} references unknown employee {earn.employee_uuid}")
    for uid, slip in a.payslips.items():
        if slip.pay_run_uuid not in a.pay_runs:
            raise ValueError(f"payslip {uid} references unknown pay run {slip.pay_run_uuid}")
        if slip.employee_uuid not in a.employees:
            raise ValueError(f"payslip {uid} references unknown employee {slip.employee_uuid}")
    for uid, liab in a.tax_liabilities.items():
        if liab.pay_run_uuid and liab.pay_run_uuid not in a.pay_runs:
            raise ValueError(f"liability {uid} references unknown pay run {liab.pay_run_uuid}")
        if liab.status not in ("accrued", "scheduled", "deposited", "filed", "overdue"):
            raise ValueError(f"liability {uid} has invalid status {liab.status}")
    for uid, dep in a.tax_deposits.items():
        for lid in dep.liability_ids:
            if lid not in a.tax_liabilities:
                raise ValueError(f"deposit {uid} references unknown liability {lid}")
    for uid, ff in a.funding_files.items():
        if ff.pay_run_uuid not in a.pay_runs:
            raise ValueError(f"funding file {uid} references unknown pay run {ff.pay_run_uuid}")
    for uid, evt in a.ledger_events.items():
        if evt.type not in _LEDGER_EVENT_TYPES:
            raise ValueError(f"ledger event {uid} has unknown type {evt.type}")

    for uid, emp in a.employees.items():
        prev = b.employees.get(uid)
        if prev is None:
            continue
        for field in _IMMUTABLE_EMPLOYEE_FIELDS:
            if getattr(prev, field) != getattr(emp, field):
                raise ValueError(f"employee {uid} identity field {field} is immutable")

    for uid, run in a.pay_runs.items():
        prev = b.pay_runs.get(uid)
        if prev is None:
            continue
        if prev.processed:
            if run.processed is not True or prev.status != run.status:
                raise ValueError(f"processed pay run {uid} cannot change status")
            if prev.check_date != run.check_date:
                raise ValueError(f"processed pay run {uid} cannot change its check date")
            if prev.totals.model_dump() != run.totals.model_dump():
                raise ValueError(f"processed pay run {uid} totals are immutable")

    if mode == "seed":
        for uid, emp in a.employees.items():
            prev = b.employees.get(uid)
            if prev is not None and prev.employee_id != emp.employee_id:
                raise ValueError(f"employee {uid} employee_id copy conflicts with the seeded row")


# ---------------------------------------------------------------------------
# environment
# ---------------------------------------------------------------------------

class PayrollRunSettlementDesk:
    """Pay-run and payroll-tax settlement desk for one client employer."""

    def __init__(self, config: dict):
        """Initialize the environment; ALL state lives in self.config."""
        self.config = PayrollRunSettlementDeskState(**config)

    # -- internal helpers ---------------------------------------------------

    def _today(self) -> str:
        return self.config.company.today

    def _next(self, kind: str) -> int:
        n = int(self.config.counters.get(kind, 1))
        self.config.counters[kind] = n + 1
        return n

    def _new_id(self, kind: str, prefix: str, width: int = 5) -> str:
        return f"{prefix}{self._next(kind):0{width}d}"

    def _refusal(self, category: str, message: str, detail: Optional[dict] = None) -> dict:
        body = {"error_key": "request", "category": category, "message": message}
        if detail:
            body["details"] = detail
        return {"errors": [body]}

    def _error(self, code: int, etype: str, message: str, source: str, details: dict) -> dict:
        return {"success": False, "error": {"code": code, "type": etype, "message": message,
                                            "source": source, "details": details}}

    def _emit(self, event_type: str, pay_run_uuid: Optional[str] = None,
              liability_ids: Optional[List[str]] = None, origin: str = "desk",
              payload_ref: str = "") -> str:
        eid = self._new_id("event", "evt_", 5)
        self.config.ledger_events[eid] = LedgerEvent(
            event_id=eid, pay_run_uuid=pay_run_uuid or "", liability_ids=liability_ids or [],
            type=event_type, origin=origin, created_at=self.config.current_time,
            payload_ref=payload_ref,
        )
        return eid

    def _employee(self, employee_uuid: Optional[str]) -> Optional[Employee]:
        if not employee_uuid:
            return None
        return self.config.employees.get(employee_uuid)

    def _run(self, payroll_uuid: Optional[str]) -> Optional[PayRun]:
        if not payroll_uuid:
            return None
        return self.config.pay_runs.get(payroll_uuid)

    def _current_compensation(self, employee_uuid: str, as_of: str) -> Optional[Compensation]:
        cands = [c for c in self.config.compensations.values()
                 if c.employee_uuid == employee_uuid and c.effective_date <= as_of]
        if not cands:
            return None
        cands.sort(key=lambda c: (c.effective_date, c.compensation_uuid))
        return cands[-1]

    def _location(self, employee: Employee) -> Optional[WorkLocation]:
        return self.config.locations.get(employee.work_location_id)

    def _run_locked(self, employee_uuid: str) -> bool:
        for run in self.config.pay_runs.values():
            if run.status in ("approved", "submitted") and employee_uuid in run.employee_uuids:
                return True
        return False

    def _periods_per_year(self, run: PayRun) -> int:
        if run.withholding_pay_period and run.withholding_pay_period in WITHHOLDING_PERIODS:
            return WITHHOLDING_PERIODS[run.withholding_pay_period]
        sched = self.config.pay_schedules.get(run.pay_period.pay_schedule_uuid)
        if sched is not None:
            return FREQUENCY_PERIODS.get(sched.frequency, 26)
        return 26

    def _speed_cutoff(self, check_date: str, speed: str) -> tuple:
        w = self.config.company.policy_windows
        if speed == "two_day":
            return _add_days(check_date, -w.two_day_cutoff_days), "23:00"
        if speed == "fast_ach":
            return _add_days(check_date, -w.fast_ach_cutoff_days), "23:00"
        if speed == "same_day":
            return check_date, w.same_day_cutoff_hour
        return _add_days(check_date, -w.payment_speed_four_day_cutoff_days), "23:00"

    def _speed_offset(self, speed: str) -> int:
        return {"four_day": 4, "two_day": 2, "fast_ach": 1, "same_day": 0}.get(speed, 4)

    def _deadline_status(self, days_remaining: int, done: bool = False) -> str:
        if done:
            return "met"
        if days_remaining < 0:
            return "overdue"
        if days_remaining <= 3:
            return "due_soon"
        return "upcoming"

    def _make_deadline(self, deadline_id: str, category: str, entity_ref: str, obligation: str,
                       basis_field: str, basis_at: str, due_at: str,
                       consequence: str, source: str, done: bool = False) -> Deadline:
        days = _days_between(self._today(), due_at[:10])
        return Deadline(
            deadline_id=deadline_id,
            category=category, entity_ref=entity_ref, obligation=obligation,
            basis_field=basis_field, basis_at=basis_at, due_at=due_at,
            days_remaining=days,
            status=self._deadline_status(days, done),
            consequence=consequence, source=source,
        )

    # -- deposit date rules -------------------------------------------------

    def _semiweekly_due(self, payment_date: str) -> tuple:
        d = date.fromisoformat(payment_date)
        wd = d.weekday()
        if wd in (2, 3, 4):
            offset = {2: 7, 3: 6, 4: 5}[wd]
            rule = "semiweekly_wed_fri"
        else:
            offset = {5: 6, 6: 5, 0: 4, 1: 3}[wd]
            rule = "semiweekly_sat_tue"
        return _roll_forward(_add_days(payment_date, offset)), rule

    def _monthly_due(self, payment_date: str) -> str:
        d = date.fromisoformat(payment_date)
        y, m = d.year, d.month + 1
        if m > 12:
            y, m = y + 1, 1
        return _roll_forward(
            date(y, m, min(self.config.company.policy_windows.monthly_deposit_day,
                           calendar.monthrange(y, m)[1])).isoformat())

    def _due_for(self, jurisdiction: str, payment_date: str, schedule: str,
                 day_total: float) -> tuple:
        if jurisdiction.startswith("state") or jurisdiction.startswith("local"):
            return _roll_forward(_month_after(_quarter_end(payment_date))), "state_quarterly"
        if jurisdiction == "federal_futa":
            return _month_after(_quarter_end(payment_date)), "futa_quarterly_500_threshold"
        if schedule == "semiweekly":
            due, rule = self._semiweekly_due(payment_date)
        else:
            due, rule = self._monthly_due(payment_date), "monthly_15th"
        threshold = self.config.company.policy_windows.next_day_deposit_threshold
        if jurisdiction == "federal_941" and day_total >= threshold:
            return _next_business_day(payment_date), "next_day_100k"
        return due, rule

    # -- read views ---------------------------------------------------------

    def _employee_view(self, emp: Employee, light: bool = False) -> dict:
        loc = self._location(emp)
        view = {
            "employee_uuid": emp.employee_uuid,
            "employee_id": emp.employee_id,
            "first_name": emp.first_name,
            "last_name": emp.last_name,
            "ssn_last_four": emp.ssn_last_four,
            "work_location_id": emp.work_location_id,
            "work_state": loc.state if loc is not None else None,
            "residence_state": emp.residence_state,
            "flsa_status": emp.flsa_status,
            "pay_type": emp.pay_type,
            "pay_group": emp.pay_group,
            "hire_date": emp.hire_date,
            "termination_date": emp.termination_date,
            "status": emp.status,
            "payment_method": emp.payment_method,
        }
        if light:
            return view
        comp = self._current_compensation(emp.employee_uuid, self._today())
        view["current_compensation"] = comp.model_dump() if comp is not None else None
        fed = self.config.federal_tax_elections.get(emp.employee_uuid)
        view["federal_tax_election"] = fed.model_dump() if fed is not None else None
        view["state_tax_elections"] = [
            e.model_dump() for e in sorted(self.config.state_tax_elections.values(),
                                           key=lambda x: (x.employee_uuid, x.state))
            if e.employee_uuid == emp.employee_uuid
        ]
        view["deductions"] = [
            d.model_dump() for d in sorted(self.config.deductions.values(), key=lambda x: x.deduction_uuid)
            if d.employee_uuid == emp.employee_uuid and d.end_date is None
        ]
        view["garnishments"] = [
            g.model_dump() for g in sorted(self.config.garnishments.values(), key=lambda x: x.garnishment_uuid)
            if g.employee_uuid == emp.employee_uuid
        ]
        view["bank_accounts"] = [
            {**b.model_dump(), "account_number_masked": "****" + b.account_number_masked[-4:] if b.account_number_masked else ""}
            for b in sorted(self.config.bank_accounts.values(), key=lambda x: (x.priority, x.bank_account_uuid))
            if b.employee_uuid == emp.employee_uuid
        ]
        view["work_location"] = loc.model_dump() if loc is not None else None
        return view

    def _run_view(self, run: PayRun, include: Optional[str] = None) -> dict:
        meta = run.payroll_status_meta.model_dump()
        meta["cancellable"] = run.status in ("draft", "calculated", "approved")
        deadlines = []
        for d in run.deadlines_created:
            item = d.model_dump()
            item["days_remaining"] = _days_between(self._today(), d.due_at[:10])
            item["status"] = self._deadline_status(item["days_remaining"],
                                                   run.status in ("processed", "voided"))
            deadlines.append(item)
        view = {
            "uuid": run.payroll_uuid,
            "payroll_uuid": run.payroll_uuid,
            "company_uuid": run.company_uuid,
            "status": run.status,
            "off_cycle": run.off_cycle,
            "off_cycle_reason": run.off_cycle_reason,
            "final_termination_payroll": run.final_termination_payroll,
            "withholding_pay_period": run.withholding_pay_period,
            "skip_regular_deductions": run.skip_regular_deductions,
            "fixed_withholding_rate": run.fixed_withholding_rate,
            "processed": run.processed,
            "processed_date": run.processed_date,
            "calculated_at": run.calculated_at,
            "pay_period": run.pay_period.model_dump(),
            "check_date": run.check_date,
            "payroll_deadline": run.payroll_deadline,
            "payroll_status_meta": meta,
            "payroll_late": run.payroll_late,
            "totals": run.totals.model_dump(),
            "employee_uuids": list(run.employee_uuids),
            "excluded_employee_uuids": list(run.excluded_employee_uuids),
            "submission_blockers": [b.model_dump() for b in run.submission_blockers],
            "credit_blockers": [b.model_dump() for b in run.credit_blockers],
            "processing_request": run.processing_request.model_dump() if run.processing_request else None,
            "payment_speed_changed": run.payment_speed_changed.model_dump() if run.payment_speed_changed else None,
            "tax_liabilities_to_accrue": [l.model_dump() for l in run.tax_liabilities_to_accrue],
            "deadlines_created": deadlines,
            "created_at": run.created_at,
        }
        if include and "taxes" in include:
            view["payroll_taxes"] = [t.model_dump() for t in run.payroll_taxes]
        if include and "reversals" in include:
            view["reversals"] = sorted(
                r.payroll_uuid for r in self.config.pay_runs.values()
                if r.off_cycle and r.off_cycle_reason == "Reversal" and r.pay_period.pay_schedule_uuid == run.payroll_uuid
            )
        if include and "risk_blockers" in include:
            view["risk_blockers"] = [b.model_dump() for b in run.credit_blockers] + \
                                    [b.model_dump() for b in run.submission_blockers]
        return view

    def _payslip_view(self, slip: Payslip, include_payment: bool = True) -> dict:
        view = slip.model_dump()
        if include_payment:
            view["payment_method"] = slip.payment_method
        return view

    def _liability_view(self, liab: TaxLiability) -> dict:
        view = liab.model_dump()
        view["days_remaining"] = _days_between(self._today(), liab.due_date)
        return view

    # ======================================================================
    # Profile & reference
    # ======================================================================

    @tool
    def get_company_profile(self) -> dict:
        """Read the account seed and precondition every derived workflow.

        Returns:
            Dictionary with the Company fields including depositor_schedule,
            policy_windows, today, futa_rate_effective and the masked funding account.
        """
        company = self.config.company
        acct = company.funding_account.model_dump()
        acct["account_number_masked"] = "****" + acct["account_number_masked"][-4:] if acct["account_number_masked"] else ""
        return {
            "company_uuid": company.company_uuid,
            "legal_name": company.legal_name,
            "ein": company.ein,
            "entity_type": company.entity_type,
            "filing_address": company.filing_address.model_dump(),
            "primary_state": company.primary_state,
            "depositor_schedule": company.depositor_schedule,
            "depositor_schedule_effective_year": company.depositor_schedule_effective_year,
            "futa_rate_effective": company.futa_rate_effective,
            "funding_account": acct,
            "payment_speed": company.payment_speed,
            "third_party_designee": company.third_party_designee.model_dump() if company.third_party_designee else None,
            "policy_windows": company.policy_windows.model_dump(),
            "today": company.today,
        }

    @tool
    def get_reference_data(self, table: Optional[str] = None,
                           query: Optional[str] = None, limit: int = 50) -> dict:
        """Look up a shipped controlled-vocabulary table before a write.

        Args:
            table: Table name; null returns every table.
            query: Optional case-insensitive substring filter over row values.
            limit: Maximum rows to return.

        Returns:
            Dictionary with table, total_results and items.
        """
        tables = self.config.reference_tables
        if limit is None or limit < 0:
            limit = 50
        if table is None:
            rows: List[Dict[str, Union[str, int, float, bool]]] = []
            for name in sorted(tables):
                for row in tables[name].items:
                    rows.append({**row, "table": name})
            if query:
                needle = query.lower()
                rows = [r for r in rows if any(needle in str(v).lower() for v in r.values())]
            return {"table": "all", "total_results": len(rows), "items": rows[:limit]}
        if table not in tables:
            return self._refusal("invalid_attribute_value", "Unknown reference table.",
                                 {"table": table})
        rows = list(tables[table].items)
        if query:
            needle = query.lower()
            rows = [r for r in rows if any(needle in str(v).lower() for v in r.values())]
        return {"table": table, "total_results": len(rows), "items": rows[:limit]}

    # ======================================================================
    # Employee payroll setup
    # ======================================================================

    @tool
    def list_employees(self, status: Optional[str] = None,
                       work_location_id: Optional[str] = None,
                       pay_group: Optional[str] = None,
                       limit: int = 25, offset: int = 0) -> dict:
        """Find employees and their employee_uuid values.

        Args:
            status: active or terminated; null means all.
            work_location_id: Filter by work location.
            pay_group: Filter by pay group.
            limit: Page size.
            offset: Page offset.

        Returns:
            Dictionary with employees, total_elements and page.
        """
        if limit is None or limit <= 0 or offset is None or offset < 0:
            return self._refusal("invalid_attribute_value", "Invalid pagination.")
        if status is not None and status not in ("active", "terminated"):
            return self._refusal("invalid_attribute_value", "Invalid status filter.")
        rows = []
        for uid in sorted(self.config.employees):
            emp = self.config.employees[uid]
            if status is not None and emp.status != status:
                continue
            if work_location_id is not None and emp.work_location_id != work_location_id:
                continue
            if pay_group is not None and emp.pay_group != pay_group:
                continue
            rows.append(self._employee_view(emp, light=True))
        page = offset // limit + 1
        return {
            "employees": rows[offset:offset + limit],
            "total_elements": len(rows),
            "page": page,
        }

    @tool
    def get_employee(self, employee_uuid: Optional[str] = None) -> dict:
        """Read one payroll worker with compensation, elections, deductions and garnishments.

        The employee's work location is not embedded; the projection carries only
        ``work_location_id``, which ``get_work_location`` resolves.

        Args:
            employee_uuid: Employee payroll key.

        Returns:
            Dictionary with the Employee projection, its nested payroll setup and the
            related work_location_id.
        """
        emp = self._employee(employee_uuid)
        if emp is None:
            return self._refusal("not_found", "The requested resource was not found.")
        view = self._employee_view(emp)
        view.pop("work_location", None)
        return view

    @tool
    def get_work_location(self, work_location_id: Optional[str] = None) -> dict:
        """Resolve the work_location_id returned by get_employee into its WorkLocation record.

        Args:
            work_location_id: Location key taken from get_employee's work_location_id.

        Returns:
            Dictionary with the WorkLocation record including location_id, state, city,
            postal_code, sui_account_number, sui_rate_effective, sui_wage_base,
            sdi_employee_rate, local_tax_code and reciprocity_state.
        """
        loc = self.config.locations.get(work_location_id or "")
        if loc is None:
            return self._refusal("not_found", "The requested resource was not found.")
        return loc.model_dump()

    @tool
    def set_compensation(self, employee_uuid: Optional[str] = None, rate: Optional[str] = None,
                         rate_type: str = "hourly", payment_unit: str = "Hour",
                         effective_date: Optional[str] = None, flsa_status: Optional[str] = None,
                         change_reason: str = "hire") -> dict:
        """Establish the effective-dated compensation rate the calculator uses.

        Args:
            employee_uuid: Employee to compensate.
            rate: Decimal rate string.
            rate_type: hourly, annual or per_pay_period.
            payment_unit: Hour, Year, Week, Month or Pay period.
            effective_date: YYYY-MM-DD; defaults to today.
            flsa_status: exempt or non_exempt; defaults to the employee's status.
            change_reason: hire, promotion, merit, market_adjustment or correction.

        Returns:
            Dictionary with the new compensation row and a confirmation message.
        """
        emp = self._employee(employee_uuid)
        if emp is None:
            return self._refusal("not_found", "The requested resource was not found.")
        if rate is None:
            return self._refusal("invalid_attribute_value", "Compensation rate is required.")
        try:
            value = float(rate)
        except (TypeError, ValueError):
            return self._refusal("invalid_attribute_value", "Compensation rate is invalid.")
        if value < 0:
            return self._refusal("invalid_attribute_value", "Compensation rate is invalid.")
        if rate_type not in ("hourly", "annual", "per_pay_period"):
            return self._refusal("invalid_attribute_value", "Invalid rate_type.")
        if change_reason not in ("hire", "promotion", "merit", "market_adjustment", "correction"):
            return self._refusal("invalid_attribute_value", "Invalid change_reason.")
        eff = effective_date or self._today()
        try:
            date.fromisoformat(eff)
        except ValueError:
            return self._refusal("invalid_attribute_value", "Invalid effective_date.")
        for run in self.config.pay_runs.values():
            if run.processed and run.pay_period.end_date >= eff and not run.off_cycle:
                return self._refusal("invalid_attribute_value",
                                     "Compensation locked: a processed pay period ends on or after the effective date.")
        flsa = flsa_status or emp.flsa_status
        if flsa not in ("exempt", "non_exempt"):
            return self._refusal("invalid_attribute_value", "Invalid flsa_status.")
        existing = None
        for comp in self.config.compensations.values():
            if comp.employee_uuid == emp.employee_uuid and comp.effective_date == eff:
                existing = comp
                break
        if existing is not None:
            existing.rate = _money(value)
            existing.rate_type = rate_type
            existing.payment_unit = payment_unit
            existing.flsa_status = flsa
            existing.change_reason = change_reason
            row = existing
        else:
            cid = self._new_id("compensation", "cmp_", 5)
            row = Compensation(
                compensation_uuid=cid, employee_uuid=emp.employee_uuid, rate=_money(value),
                rate_type=rate_type, payment_unit=payment_unit, effective_date=eff,
                flsa_status=flsa, change_reason=change_reason,
            )
            self.config.compensations[cid] = row
        return {
            "compensation_uuid": row.compensation_uuid,
            "employee_uuid": row.employee_uuid,
            "rate": row.rate,
            "rate_type": row.rate_type,
            "payment_unit": row.payment_unit,
            "effective_date": row.effective_date,
            "flsa_status": row.flsa_status,
            "change_reason": row.change_reason,
            "message": "Compensation set.",
        }

    @tool
    def set_payment_method(self, employee_uuid: Optional[str] = None, payment_method: str = "direct_deposit",
                           bank_accounts: Optional[List[Dict[str, Union[str, float, int, bool]]]] = None) -> dict:
        """Configure the pay path and replace the split-deposit set atomically.

        Args:
            employee_uuid: Employee to configure.
            payment_method: direct_deposit or check.
            bank_accounts: List of {routing_number, account_number, account_type,
                allocation_type, allocation_value, priority}.

        Returns:
            Dictionary with the employee, payment method, bank accounts and payout status.
        """
        emp = self._employee(employee_uuid)
        if emp is None:
            return self._refusal("not_found", "The requested resource was not found.")
        if payment_method not in ("direct_deposit", "check"):
            return self._refusal("invalid_attribute_value", "Invalid payment_method.")
        if self._run_locked(emp.employee_uuid):
            return self._refusal("invalid_attribute_value",
                                 "Payout locked: the employee is in an approved or submitted pay run.")
        accounts = bank_accounts or []
        if not isinstance(accounts, list):
            return self._refusal("invalid_attribute_value", "bank_accounts must be a list.")
        prepared = []
        seen_priority = []
        percent_total = 0.0
        remainder_count = 0
        for item in accounts:
            if not isinstance(item, dict):
                return self._refusal("invalid_attribute_value", "Each bank account must be an object.")
            routing = str(item.get("routing_number", ""))
            if not _valid_routing(routing):
                return self._refusal("invalid_attribute_value", "Invalid routing number.",
                                     {"routing_number": routing})
            account_type = str(item.get("account_type", "checking"))
            if account_type not in ("checking", "savings"):
                return self._refusal("invalid_attribute_value", "Invalid account_type.")
            allocation_type = str(item.get("allocation_type", "remainder"))
            if allocation_type not in ("amount", "percent", "remainder"):
                return self._refusal("invalid_attribute_value", "Invalid allocation_type.")
            raw_value = item.get("allocation_value", "")
            allocation_value = "" if raw_value is None else str(raw_value)
            if allocation_type == "remainder":
                remainder_count += 1
            elif allocation_type == "percent":
                try:
                    pct = float(allocation_value)
                except (TypeError, ValueError):
                    return self._refusal("invalid_attribute_value", "Allocation percent is invalid.")
                if pct < 0 or pct > 100:
                    return self._refusal("invalid_attribute_value", "Allocation percent is out of range.")
                percent_total += pct
            else:
                try:
                    if float(allocation_value) < 0:
                        return self._refusal("invalid_attribute_value", "Allocation amount is invalid.")
                except (TypeError, ValueError):
                    return self._refusal("invalid_attribute_value", "Allocation amount is invalid.")
            try:
                priority = int(item.get("priority", 1))
            except (TypeError, ValueError):
                return self._refusal("invalid_attribute_value", "Invalid priority.")
            if priority < 1 or priority > 10 or priority in seen_priority:
                return self._refusal("invalid_attribute_value", "Priority must be unique between 1 and 10.")
            seen_priority.append(priority)
            prepared.append({
                "routing_number": routing,
                "account_number_masked": str(item.get("account_number", item.get("account_number_masked", ""))),
                "account_type": account_type,
                "allocation_type": allocation_type,
                "allocation_value": allocation_value,
                "priority": priority,
            })
        if percent_total > 100.0:
            return self._refusal("invalid_attribute_value", "Allocation exceeds 100 percent.")
        if remainder_count > 1:
            return self._refusal("invalid_attribute_value", "Only one remainder allocation is allowed.")
        existing = [b for b in self.config.bank_accounts.values() if b.employee_uuid == emp.employee_uuid]
        status_by_key = {(b.routing_number, b.account_number_masked, b.account_type): b.payout_status
                         for b in existing}
        for b in existing:
            self.config.bank_accounts.pop(b.bank_account_uuid, None)
        created = []
        for item in prepared:
            bid = self._new_id("bank_account", "ba_", 5)
            key = (item["routing_number"], item["account_number_masked"], item["account_type"])
            row = BankAccount(
                bank_account_uuid=bid, employee_uuid=emp.employee_uuid,
                routing_number=item["routing_number"],
                account_number_masked=item["account_number_masked"],
                account_type=item["account_type"],
                allocation_type=item["allocation_type"],
                allocation_value=item["allocation_value"],
                priority=item["priority"],
                payout_status=status_by_key.get(key, "needs_verification"),
            )
            self.config.bank_accounts[bid] = row
            created.append(row)
        emp.payment_method = payment_method
        payout_status = "active" if all(b.payout_status == "active" for b in created) else "needs_verification"
        if not created:
            payout_status = "active" if payment_method == "check" else "needs_verification"
        return {
            "employee_uuid": emp.employee_uuid,
            "payment_method": emp.payment_method,
            "bank_accounts": [
                {**b.model_dump(),
                 "account_number_masked": ("****" + b.account_number_masked[-4:]) if b.account_number_masked else ""}
                for b in sorted(created, key=lambda x: x.priority)
            ],
            "payout_status": payout_status,
        }

    @tool
    def set_federal_tax_election(self, employee_uuid: Optional[str] = None,
                                 w4_version: str = "2020_or_later",
                                 filing_status: str = "single_or_mfs",
                                 step2_checkbox: bool = False,
                                 step3_dependents_amount: str = "0.00",
                                 step4a_other_income: str = "0.00",
                                 step4b_deductions: str = "0.00",
                                 step4c_extra_withholding: str = "0.00",
                                 exempt: bool = False,
                                 nonresident_alien: bool = False,
                                 effective_date: Optional[str] = None) -> dict:
        """Record the Form W-4 election the withholding engine consumes.

        Args:
            employee_uuid: Employee to configure.
            w4_version: 2020_or_later or 2019_or_earlier.
            filing_status: single_or_mfs, married_filing_jointly or head_of_household.
            step2_checkbox: Multiple-jobs checkbox.
            step3_dependents_amount: Annual reduction amount.
            step4a_other_income: Annual wage increase.
            step4b_deductions: Annual wage decrease.
            step4c_extra_withholding: Per-pay-period addition.
            exempt: Exempt from income-tax withholding.
            nonresident_alien: Adds the published per-period wage adjustment.
            effective_date: YYYY-MM-DD; defaults to today.

        Returns:
            Dictionary with the stored federal election.
        """
        emp = self._employee(employee_uuid)
        if emp is None:
            return self._refusal("not_found", "The requested resource was not found.")
        if w4_version not in ("2020_or_later", "2019_or_earlier"):
            return self._refusal("invalid_attribute_value", "Invalid w4_version.")
        if filing_status not in ("single_or_mfs", "married_filing_jointly", "head_of_household"):
            return self._refusal("invalid_attribute_value", "Invalid filing_status.")
        if self._run_locked(emp.employee_uuid):
            return self._refusal("invalid_attribute_value",
                                 "Election locked: the employee is in an approved or submitted pay run.")
        prev = self.config.federal_tax_elections.get(emp.employee_uuid)
        if prev is not None and prev.lock_in_letter and prev.filing_status != filing_status:
            return self._refusal("invalid_attribute_value",
                                 "A lock-in letter on file caps the filing status.")
        try:
            a = float(step4a_other_income or 0.0)
            b = float(step4b_deductions or 0.0)
            c = float(step4c_extra_withholding or 0.0)
            s3 = float(step3_dependents_amount or 0.0)
        except (TypeError, ValueError):
            return self._refusal("invalid_attribute_value", "Withholding amounts must be decimal strings.")
        eff = effective_date or self._today()
        try:
            date.fromisoformat(eff)
        except ValueError:
            return self._refusal("invalid_attribute_value", "Invalid effective_date.")
        if w4_version == "2019_or_earlier":
            a += 12900.0 if filing_status == "married_filing_jointly" else 8600.0
        row = FederalTaxElection(
            employee_uuid=emp.employee_uuid, w4_version=w4_version, filing_status=filing_status,
            step2_checkbox=bool(step2_checkbox), step3_dependents_amount=_money(s3),
            step4a_other_income=_money(a), step4b_deductions=_money(b),
            step4c_extra_withholding=_money(c), exempt=bool(exempt),
            nonresident_alien=bool(nonresident_alien),
            lock_in_letter=prev.lock_in_letter if prev is not None else False,
            effective_date=eff,
        )
        self.config.federal_tax_elections[emp.employee_uuid] = row
        return row.model_dump()

    @tool
    def set_state_tax_election(self, employee_uuid: Optional[str] = None, state: Optional[str] = None,
                               state_form: Optional[str] = None, resident_state: Optional[str] = None,
                               filing_status: Optional[str] = None, allowances: Optional[int] = None,
                               additional_withholding: str = "0.00", exempt: bool = False,
                               reciprocity_certificate_on_file: bool = False,
                               effective_date: Optional[str] = None) -> dict:
        """Record the state equivalent of Form W-4 or a no-tax-state marker.

        Args:
            employee_uuid: Employee to configure.
            state: Two-letter withholding state.
            state_form: State equivalent form key.
            resident_state: Two-letter residence state.
            filing_status: State-specific filing status.
            allowances: State-specific allowance count.
            additional_withholding: Fixed per-period addition.
            exempt: Exempt where the state permits.
            reciprocity_certificate_on_file: Suppresses resident-state withholding.
            effective_date: YYYY-MM-DD; defaults to today.

        Returns:
            Dictionary with the stored state election.
        """
        emp = self._employee(employee_uuid)
        if emp is None:
            return self._refusal("not_found", "The requested resource was not found.")
        if not state:
            return self._refusal("invalid_attribute_value", "State is required.")
        state_code = str(state).upper()
        registered = [loc for loc in self.config.locations.values() if loc.state == state_code]
        if not registered:
            return self._refusal("invalid_attribute_value",
                                 f"No state registration exists for {state_code}.",
                                 {"state": state_code})
        if state_code in NO_INCOME_TAX_STATES and state_form != f"{state_code}_none":
            return self._refusal("invalid_attribute_value",
                                 f"{state_code} levies no state income tax; no withholding form is filed.",
                                 {"state": state_code})
        eff = effective_date or self._today()
        try:
            date.fromisoformat(eff)
        except ValueError:
            return self._refusal("invalid_attribute_value", "Invalid effective_date.")
        try:
            extra = float(additional_withholding or 0.0)
        except (TypeError, ValueError):
            return self._refusal("invalid_attribute_value", "additional_withholding must be a decimal string.")
        if allowances is not None and int(allowances) < 0:
            return self._refusal("invalid_attribute_value", "allowances must be non-negative.")
        row = StateTaxElection(
            employee_uuid=emp.employee_uuid, state=state_code,
            state_form=state_form or "", resident_state=resident_state or emp.residence_state,
            filing_status=filing_status, allowances=allowances,
            additional_withholding=_money(extra), exempt=bool(exempt),
            reciprocity_certificate_on_file=bool(reciprocity_certificate_on_file),
            effective_date=eff,
        )
        self.config.state_tax_elections[f"{emp.employee_uuid}:{state_code}"] = row
        return row.model_dump()

    @tool
    def add_deduction(self, employee_uuid: Optional[str] = None, deduction_type: Optional[str] = None,
                      amount: Optional[str] = None, percent: Optional[float] = None,
                      basis: Optional[str] = None, employer_contribution: str = "0.00",
                      annual_goal: Optional[str] = None, effective_date: Optional[str] = None,
                      end_date: Optional[str] = None, deduction_uuid: Optional[str] = None) -> dict:
        """Stand up a recurring deduction or end an existing one.

        Args:
            employee_uuid: Employee the deduction applies to.
            deduction_type: Key of deduction_types.
            amount: Fixed amount.
            percent: Percentage of basis between 0 and 1.
            basis: gross, federal_taxable or net.
            employer_contribution: Employer match amount.
            annual_goal: Optional annual limit.
            effective_date: YYYY-MM-DD; defaults to today.
            end_date: End date to terminate.
            deduction_uuid: Existing deduction to terminate.

        Returns:
            Dictionary with the stored deduction row.
        """
        emp = self._employee(employee_uuid)
        if emp is None:
            return self._refusal("not_found", "The requested resource was not found.")
        if deduction_uuid:
            existing = self.config.deductions.get(deduction_uuid)
            if existing is None or (employee_uuid and existing.employee_uuid != emp.employee_uuid):
                return self._refusal("not_found", "The requested resource was not found.")
            existing.end_date = end_date or self._today()
            return existing.model_dump()
        if not deduction_type or deduction_type not in DEDUCTION_ATTRS:
            return self._refusal("invalid_attribute_value", "Unknown deduction type.",
                                 {"deduction_type": deduction_type})
        if amount is None and percent is None:
            return self._refusal("invalid_attribute_value", "An amount or a percent is required.")
        if percent is not None:
            if basis == "net":
                return self._refusal("invalid_attribute_value", "A percent of net is not allowed.")
            if percent < 0 or percent > 1:
                return self._refusal("invalid_attribute_value", "percent must be between 0 and 1.")
            if basis not in (None, "gross", "federal_taxable"):
                return self._refusal("invalid_attribute_value", "Invalid basis.")
        if amount is not None:
            try:
                if float(amount) < 0:
                    return self._refusal("invalid_attribute_value", "amount must be non-negative.")
            except (TypeError, ValueError):
                return self._refusal("invalid_attribute_value", "amount must be a decimal string.")
        if annual_goal is not None:
            try:
                if float(annual_goal) < 0:
                    return self._refusal("invalid_attribute_value", "annual_goal must be non-negative.")
            except (TypeError, ValueError):
                return self._refusal("invalid_attribute_value",
                                     "annual_goal must be a decimal string.")
        eff = effective_date or self._today()
        try:
            date.fromisoformat(eff)
        except ValueError:
            return self._refusal("invalid_attribute_value", "Invalid effective_date.")
        try:
            contribution = float(employer_contribution or 0.0)
        except (TypeError, ValueError):
            return self._refusal("invalid_attribute_value", "employer_contribution must be a decimal string.")
        pretax, fica_exempt, _allowed = DEDUCTION_ATTRS[deduction_type]
        did = self._new_id("deduction", "ded_", 5)
        row = Deduction(
            deduction_uuid=did, employee_uuid=emp.employee_uuid, deduction_type=deduction_type,
            amount=_money(float(amount)) if amount is not None else None,
            percent=float(percent) if percent is not None else None,
            basis=basis or ("gross" if amount is None else None),
            pretax=pretax, fica_exempt=fica_exempt,
            employer_contribution=_money(contribution),
            annual_goal=str(annual_goal) if annual_goal is not None else None,
            effective_date=eff, end_date=end_date,
        )
        self.config.deductions[did] = row
        return row.model_dump()

    @tool
    def add_garnishment(self, employee_uuid: Optional[str] = None, garnishment_type: Optional[str] = None,
                        case_number: Optional[str] = None, issuing_agency: Optional[str] = None,
                        payee_name: Optional[str] = None, remittance_address: Optional[str] = None,
                        amount: Optional[str] = None, percent_of_disposable: Optional[float] = None,
                        cap_basis: Optional[str] = None, arrears_amount: str = "0.00",
                        start_date: Optional[str] = None, garnishment_uuid: Optional[str] = None) -> dict:
        """Register a withholding order and apply the statutory cap, or release one.

        Args:
            employee_uuid: Employee subject to the order.
            garnishment_type: Key of garnishment_types.
            case_number: Court or agency docket.
            issuing_agency: Issuing agency.
            payee_name: Payee to remit to.
            remittance_address: Remittance address.
            amount: Fixed per-period amount.
            percent_of_disposable: Percentage of disposable earnings.
            cap_basis: Cap band to apply; defaults from the type.
            arrears_amount: Arrears amount, default 0.00.
            start_date: YYYY-MM-DD start date; defaults to today.
            garnishment_uuid: Existing garnishment to release.

        Returns:
            Dictionary with the stored garnishment row including cap_applied.
        """
        emp = self._employee(employee_uuid)
        if emp is None:
            return self._refusal("not_found", "The requested resource was not found.")
        if garnishment_uuid:
            existing = self.config.garnishments.get(garnishment_uuid)
            if existing is None or (employee_uuid and existing.employee_uuid != emp.employee_uuid):
                return self._refusal("not_found", "The requested resource was not found.")
            existing.total_withholding_status = "terminated"
            existing.end_date = start_date or self._today()
            return existing.model_dump()
        if not garnishment_type or garnishment_type not in GARNISHMENT_ATTRS:
            return self._refusal("invalid_attribute_value", "Unknown garnishment type.",
                                 {"garnishment_type": garnishment_type})
        default_cap, allowed_caps = GARNISHMENT_ATTRS[garnishment_type]
        chosen = cap_basis or default_cap
        if chosen not in GARNISHMENT_CAP_BASIS:
            return self._refusal("invalid_attribute_value", "Unknown cap_basis.")
        if chosen not in allowed_caps:
            return self._refusal("invalid_attribute_value",
                                 f"cap_basis {chosen} is not applicable to {garnishment_type}.")
        if amount is None and percent_of_disposable is None:
            return self._refusal("invalid_attribute_value", "An amount or a percent is required.")
        if amount is not None:
            try:
                if float(amount) < 0:
                    return self._refusal("invalid_attribute_value", "amount must be non-negative.")
            except (TypeError, ValueError):
                return self._refusal("invalid_attribute_value", "amount must be a decimal string.")
        if percent_of_disposable is not None:
            if percent_of_disposable < 0 or percent_of_disposable > 1:
                return self._refusal("invalid_attribute_value",
                                     "percent_of_disposable must be between 0 and 1.")
        try:
            arrears = float(arrears_amount or 0.0)
        except (TypeError, ValueError):
            return self._refusal("invalid_attribute_value", "arrears_amount must be a decimal string.")
        if not case_number or not issuing_agency or not payee_name or not remittance_address:
            return self._refusal("invalid_attribute_value",
                                 "case_number, issuing_agency, payee_name and remittance_address are required.")
        start = start_date or self._today()
        try:
            date.fromisoformat(start)
        except ValueError:
            return self._refusal("invalid_attribute_value", "Invalid start_date.")
        applied = chosen
        if arrears > 0 and chosen in ("support_50", "support_60"):
            applied = "support_55_arrears" if chosen == "support_50" else "support_65"
        gid = self._new_id("garnishment", "gar_", 5)
        row = Garnishment(
            garnishment_uuid=gid, employee_uuid=emp.employee_uuid,
            garnishment_type=garnishment_type, case_number=str(case_number),
            issuing_agency=str(issuing_agency), payee_name=str(payee_name),
            remittance_address=str(remittance_address),
            amount=_money(float(amount)) if amount is not None else None,
            percent_of_disposable=float(percent_of_disposable) if percent_of_disposable is not None else None,
            cap_basis=chosen, cap_applied=applied, arrears_amount=_money(arrears),
            start_date=start, end_date=None, total_withholding_status="active",
        )
        self.config.garnishments[gid] = row
        return row.model_dump()

    # ======================================================================
    # Pay-run lifecycle
    # ======================================================================

    def _period_bounds(self, schedule: PaySchedule, start_date: str) -> Optional[tuple]:
        try:
            start = date.fromisoformat(start_date)
        except ValueError:
            return None
        freq = schedule.frequency
        if freq in ("weekly", "biweekly"):
            anchor = date.fromisoformat(schedule.anchor_date)
            span = 7 if freq == "weekly" else 14
            delta = (start - anchor).days
            if delta < 0 or delta % span != 0:
                return None
            end = start + timedelta(days=span - 1)
            return start.isoformat(), end.isoformat()
        if freq == "semi_monthly":
            if start.day == 1:
                return start.isoformat(), date(start.year, start.month, 15).isoformat()
            if start.day == 16:
                return start.isoformat(), _last_day_of_month(start.year, start.month)
            return None
        if freq == "monthly":
            if start.day != 1:
                return None
            return start.isoformat(), _last_day_of_month(start.year, start.month)
        return None

    def _find_period(self, schedule_uuid: str) -> Optional[PayPeriod]:
        rows = sorted([p for p in self.config.pay_periods.values()
                       if p.pay_schedule_uuid == schedule_uuid], key=lambda p: p.start_date)
        if not rows:
            return None
        used = set()
        for run in self.config.pay_runs.values():
            if run.pay_period.pay_schedule_uuid == schedule_uuid and run.status != "voided":
                used.add(run.pay_period.start_date)
        closed = [p for p in rows if p.status == "closed"]
        for period in reversed(closed):
            if period.start_date not in used:
                return period
        if closed:
            return closed[-1]
        return rows[-1]

    def _snapshot_employees(self, schedule: PaySchedule, period_end: str, run_uuid: str) -> List[str]:
        included = []
        for uid in sorted(self.config.employees):
            emp = self.config.employees[uid]
            if emp.status != "active" or emp.pay_group != schedule.pay_group:
                continue
            loc = self._location(emp)
            if loc is None or not loc.sui_account_number:
                continue
            included.append(uid)
            comp = self._current_compensation(uid, period_end)
            if comp is None or emp.pay_type != "salary":
                continue
            periods = FREQUENCY_PERIODS.get(schedule.frequency, 26)
            try:
                value = float(comp.rate)
            except (TypeError, ValueError):
                continue
            if comp.rate_type == "annual":
                amount = value / periods
            elif comp.rate_type == "per_pay_period":
                amount = value
            else:
                continue
            eid = self._new_id("earning", "ern_", 5)
            self.config.earnings[eid] = Earning(
                earning_uuid=eid, pay_run_uuid=run_uuid, employee_uuid=uid,
                earning_type="regular", hours=None, rate=None, multiplier=1.0,
                amount=_money(amount), taxable=True,
            )
        return included

    def _build_run(self, run: PayRun) -> List[str]:
        preview: List[TaxLiability] = []
        preview = self._preview_liabilities(run, run.check_date)
        run.tax_liabilities_to_accrue = preview
        run.deadlines_created = self._preview_deadlines(run, preview)
        return [p.liability_id for p in preview]

    def _preview_liabilities(self, run: PayRun, check_date: str) -> List[TaxLiability]:
        basis: Dict[str, float] = {}
        for slip in self.config.payslips.values():
            if slip.pay_run_uuid != run.payroll_uuid:
                continue
            for line in slip.employee_taxes:
                key = (line.jurisdiction, line.name)
                basis[key] = basis.get(key, 0.0) + float(line.amount)
            for line in slip.employer_taxes:
                key = (line.jurisdiction, line.name)
                basis[key] = basis.get(key, 0.0) + float(line.amount)
        merged: Dict[tuple, float] = {}
        for (jur, name), amount in basis.items():
            if amount <= 0:
                continue
            if name in ("state_sdi",):
                key = (jur, "sdi")
            elif name == "sui":
                key = (jur, "sui")
            elif name == "futa":
                key = ("federal_futa", "futa")
            else:
                key = (jur, name)
            merged[key] = merged.get(key, 0.0) + amount
        schedule = self.config.company.depositor_schedule
        fed_day_total = sum(v for (j, _t), v in merged.items() if j == "federal_941")
        rows: List[TaxLiability] = []
        for (jur, tax_type) in sorted(merged):
            amount = round(merged[(jur, tax_type)], 2)
            if amount <= 0:
                continue
            due, rule = self._due_for(jur, check_date, schedule, fed_day_total)
            if jur == "federal_futa":
                due = self._futa_due(check_date, amount)
            lid = self._new_id("liability", "liab_", 5)
            rows.append(TaxLiability(
                liability_id=lid, pay_run_uuid=run.payroll_uuid, jurisdiction=jur,
                tax_type=tax_type, period_start=run.pay_period.start_date,
                period_end=run.pay_period.end_date, payment_date=check_date,
                amount=_money(amount), depositor_schedule=schedule, due_date=due,
                rule_applied=rule, status="accrued",
                day_accumulated_total=_money(fed_day_total if jur == "federal_941" else amount),
            ))
        return rows

    def _futa_due(self, payment_date: str, amount: float) -> str:
        q_end = _quarter_end(payment_date)
        carry = 0.0
        for liab in self.config.tax_liabilities.values():
            if liab.jurisdiction == "federal_futa" and liab.status in ("accrued", "scheduled") \
                    and liab.payment_date[:4] == payment_date[:4] and liab.payment_date < payment_date:
                carry += float(liab.amount)
        threshold = self.config.company.policy_windows.futa_deposit_threshold
        if amount + carry >= threshold or payment_date[5:7] == "10":
            return _month_after(q_end)
        if date.fromisoformat(q_end).month == 12:
            return f"{int(payment_date[:4]) + 1}-01-31"
        return _month_after(_quarter_end(_add_days(q_end, 1)))

    def _preview_deadlines(self, run: PayRun, liabilities: List[TaxLiability]) -> List[Deadline]:
        seq = 0
        out = [self._make_deadline(
            f"DDL-{run.payroll_uuid}-{seq:03d}", "pay_run_debit_cutoff", run.payroll_uuid,
            "Fund payroll before the debit cutoff or the check date moves",
            "payroll_status_meta.initial_debit_cutoff_time",
            run.payroll_status_meta.initial_debit_cutoff_time,
            run.payroll_status_meta.initial_debit_cutoff_time,
            "check date moves; payroll late", GUSTO_PROC,
        )]
        seq += 1
        for liab in liabilities:
            category = {
                "semiweekly_wed_fri": "semiweekly_deposit",
                "semiweekly_sat_tue": "semiweekly_deposit",
                "monthly_15th": "monthly_deposit",
                "next_day_100k": "next_day_deposit",
                "futa_quarterly_500_threshold": "futa_quarterly_deposit",
                "state_quarterly": "semiweekly_deposit",
            }.get(liab.rule_applied, "semiweekly_deposit")
            if liab.jurisdiction.startswith("state"):
                category = "state_withholding_quarterly_filing"
            out.append(self._make_deadline(
                f"DDL-{run.payroll_uuid}-{seq:03d}", category, liab.liability_id,
                f"Deposit {liab.tax_type} for the {liab.payment_date} pay date",
                "check_date", liab.payment_date, liab.due_date,
                "late deposit penalty", IRS_DUE_DATES,
            ))
            seq += 1
        return out

    @tool
    def list_pay_schedules(self, pay_group: Optional[str] = None) -> dict:
        """Discover the schedule and the next open pay period before opening a run.

        Args:
            pay_group: Filter by pay group; null returns all schedules.

        Returns:
            Dictionary with pay_schedules, each carrying current_period and next_period.
        """
        rows = []
        for uid in sorted(self.config.pay_schedules):
            sched = self.config.pay_schedules[uid]
            if pay_group is not None and sched.pay_group != pay_group:
                continue
            periods = sorted([p for p in self.config.pay_periods.values()
                              if p.pay_schedule_uuid == uid], key=lambda p: p.start_date)
            current = None
            for period in reversed(periods):
                if period.status == "closed":
                    current = period
                    break
            if current is None and periods:
                current = periods[-1]
            nxt = None
            if current is not None:
                following = [p for p in periods if p.start_date > current.start_date]
                if following:
                    nxt = following[0]
                else:
                    end = current.end_date
                    span = {"weekly": 7, "biweekly": 14}.get(sched.frequency)
                    if span:
                        start = _add_days(end, 1)
                        pen = _add_days(start, span - 1)
                        nxt = PayPeriod(
                            pay_period_id=f"PP-{start}", pay_schedule_uuid=uid,
                            start_date=start, end_date=pen,
                            check_date=_add_days(pen, sched.check_date_offset_days),
                            deadline_at=f"{_add_days(pen, -2)}T23:00:00Z", status="open",
                        )
            rows.append({
                "pay_schedule_uuid": sched.pay_schedule_uuid,
                "frequency": sched.frequency,
                "anchor_date": sched.anchor_date,
                "check_date_offset_days": sched.check_date_offset_days,
                "pay_group": sched.pay_group,
                "current_period": current.model_dump() if current is not None else None,
                "next_period": nxt.model_dump() if nxt is not None else None,
            })
        if pay_group is not None and not rows:
            return self._refusal("not_found", "The requested resource was not found.")
        return {"pay_schedules": rows}

    @tool
    def create_pay_run(self, pay_schedule_uuid: Optional[str] = None,
                       pay_period_start_date: Optional[str] = None,
                       check_date: Optional[str] = None, off_cycle: bool = False) -> dict:
        """Open the regular pay run for a closed pay period.

        Args:
            pay_schedule_uuid: Schedule to run.
            pay_period_start_date: Pay period start date.
            check_date: Optional check date override.
            off_cycle: Ignored here; off-cycle runs use create_off_cycle_pay_run.

        Returns:
            Dictionary with the new PayRun in draft status.
        """
        schedule = None
        if pay_schedule_uuid:
            schedule = self.config.pay_schedules.get(pay_schedule_uuid)
        if schedule is None and pay_period_start_date:
            for period in self.config.pay_periods.values():
                if period.start_date == pay_period_start_date:
                    schedule = self.config.pay_schedules.get(period.pay_schedule_uuid)
                    break
        if schedule is None:
            return self._refusal("not_found", "The requested resource was not found.")
        stored = None
        if pay_period_start_date:
            for period in self.config.pay_periods.values():
                if period.pay_schedule_uuid == schedule.pay_schedule_uuid \
                        and period.start_date == pay_period_start_date:
                    stored = period
                    break
            bounds = self._period_bounds(schedule, pay_period_start_date)
        else:
            stored = self._find_period(schedule.pay_schedule_uuid)
            bounds = (stored.start_date, stored.end_date) if stored is not None else None
        if bounds is None:
            return self._refusal("invalid_attribute_value", "Pay period not found for that schedule.")
        start_date, end_date = bounds
        if stored is not None:
            if stored.status != "closed":
                return self._refusal("invalid_attribute_value",
                                     "Pay period is not closed.", {"pay_period_id": stored.pay_period_id})
        else:
            if end_date >= self._today():
                return self._refusal("invalid_attribute_value", "Pay period is not closed.")
        for run in self.config.pay_runs.values():
            if run.pay_period.pay_schedule_uuid == schedule.pay_schedule_uuid \
                    and run.pay_period.start_date == start_date \
                    and run.status != "voided":
                return self._refusal("invalid_attribute_value",
                                     "A pay run already exists for that pay period.",
                                     {"payroll_uuid": run.payroll_uuid})
        resolved_check = check_date or (stored.check_date if stored is not None
                                        else _add_days(end_date, schedule.check_date_offset_days))
        try:
            if date.fromisoformat(resolved_check) < date.fromisoformat(end_date):
                return self._refusal("invalid_attribute_value", "Check date is before the period end.")
        except ValueError:
            return self._refusal("invalid_attribute_value", "Invalid check date.")
        speed = self.config.company.payment_speed
        cutoff_date, cutoff_time = self._speed_cutoff(resolved_check, speed)
        cutoff = f"{cutoff_date}T{cutoff_time}:00Z"
        run_id = self._new_id("pay_run", "payrun_", 5)
        run = PayRun(
            payroll_uuid=run_id, company_uuid=self.config.company.company_uuid,
            status="draft", off_cycle=False,
            pay_period=PayPeriodRef(start_date=start_date, end_date=end_date,
                                    pay_schedule_uuid=schedule.pay_schedule_uuid),
            check_date=resolved_check, payroll_deadline=cutoff,
            payroll_status_meta=PayrollStatusMeta(
                cancellable=True, expected_check_date=resolved_check,
                initial_check_date=resolved_check, expected_debit_time=cutoff,
                payroll_late=False, initial_debit_cutoff_time=cutoff,
            ),
            created_at=self.config.current_time,
        )
        self.config.pay_runs[run_id] = run
        run.employee_uuids = self._snapshot_employees(schedule, end_date, run_id)
        self._emit("pay_run.created", run_id, payload_ref=run_id)
        return self._run_view(run)

    @tool
    def list_pay_runs(self, processing_statuses: str = "processed", payroll_types: str = "regular",
                      start_date: Optional[str] = None, end_date: Optional[str] = None,
                      date_filter_by: str = "check_date", include: Optional[str] = None,
                      page: int = 1, per: int = 25, sort_order: str = "desc") -> dict:
        """The dated inventory of pay runs.

        Args:
            processing_statuses: processed or unprocessed.
            payroll_types: regular, off_cycle or external.
            start_date: Filter start date.
            end_date: Filter end date.
            date_filter_by: check_date by default.
            include: taxes, payroll_status_meta, totals, risk_blockers or reversals.
            page: Page number.
            per: Page size, maximum 100.
            sort_order: asc or desc.

        Returns:
            Dictionary with payrolls, total_elements and page.
        """
        if processing_statuses not in ("processed", "unprocessed"):
            return self._refusal("invalid_attribute_value", "Invalid filter combination.")
        if payroll_types not in ("regular", "off_cycle", "external"):
            return self._refusal("invalid_attribute_value", "Invalid filter combination.")
        if sort_order not in ("asc", "desc"):
            return self._refusal("invalid_attribute_value", "Invalid filter combination.")
        if date_filter_by not in ("check_date", "pay_period_start_date", "pay_period_end_date"):
            return self._refusal("invalid_attribute_value", "Invalid filter combination.")
        if per is None or per <= 0 or per > 100 or page is None or page < 1:
            return self._refusal("invalid_attribute_value", "Invalid filter combination.")
        want_processed = processing_statuses == "processed"
        rows = []
        for run in self.config.pay_runs.values():
            if run.processed != want_processed:
                continue
            if payroll_types == "regular" and run.off_cycle:
                continue
            if payroll_types == "off_cycle" and not run.off_cycle:
                continue
            if payroll_types == "external":
                continue
            basis = {
                "check_date": run.check_date,
                "pay_period_start_date": run.pay_period.start_date,
                "pay_period_end_date": run.pay_period.end_date,
            }[date_filter_by]
            if start_date and basis < start_date:
                continue
            if end_date and basis > end_date:
                continue
            rows.append(run)
        rows.sort(key=lambda r: (r.check_date, r.payroll_uuid), reverse=(sort_order == "desc"))
        total = len(rows)
        window = rows[(page - 1) * per:(page - 1) * per + per]
        return {
            "payrolls": [self._run_view(r, include) for r in window],
            "total_elements": total,
            "page": page,
        }

    @tool
    def get_pay_run(self, payroll_uuid: Optional[str] = None, include: Optional[str] = None) -> dict:
        """Verification read: totals, blockers and the asynchronous processing_request.

        Args:
            payroll_uuid: Pay run key.
            include: taxes, payroll_status_meta, totals, risk_blockers or reversals.

        Returns:
            Dictionary with the full Payroll object.
        """
        run = self._run(payroll_uuid)
        if run is None:
            return self._refusal("not_found", "The requested resource was not found.")
        return self._run_view(run, include)

    @tool
    def set_earnings(self, payroll_uuid: Optional[str] = None, employee_uuid: Optional[str] = None,
                     earnings: Optional[List[Dict[str, Union[str, float, int, bool]]]] = None,
                     exclude_employee: bool = False, reimbursements: str = "0.00") -> dict:
        """Enter hours and earnings for one employee on a run.

        Args:
            payroll_uuid: Run to edit.
            employee_uuid: Employee whose lines are replaced.
            earnings: List of {earning_type, hours, rate, multiplier, amount, taxable}.
            exclude_employee: Exclude the employee from the run.
            reimbursements: Non-taxable reimbursement amount.

        Returns:
            Dictionary with the employee's earning set and the recomputed line total.
        """
        run = self._run(payroll_uuid)
        if run is None:
            return self._refusal("not_found", "The requested resource was not found.")
        if run.processed or run.status in ("voided", "submitted"):
            return self._refusal("invalid_attribute_value",
                                 "Processed payrolls cannot be updated.",
                                 {"payroll_uuid": run.payroll_uuid})
        emp = self._employee(employee_uuid)
        if emp is None or emp.employee_uuid not in run.employee_uuids:
            return self._refusal("not_found", "The requested resource was not found.")
        try:
            float(reimbursements or 0.0)
        except (TypeError, ValueError):
            return self._refusal("invalid_attribute_value", "reimbursements must be a decimal string.")
        prepared = []
        for item in (earnings or []):
            if not isinstance(item, dict):
                return self._refusal("invalid_attribute_value", "Each earning must be an object.")
            etype = str(item.get("earning_type", ""))
            if etype not in {k for (k, _l, _h, _n) in EARNING_TYPES}:
                return self._refusal("invalid_attribute_value", f"Unknown earning_type {etype}.")
            if etype in ("overtime", "double_time") and emp.flsa_status == "exempt":
                return self._refusal("invalid_attribute_value",
                                     "Overtime is not applicable to exempt employees.")
            hours = item.get("hours")
            rate = item.get("rate")
            try:
                multiplier = float(item.get("multiplier", 1.0) or 1.0)
            except (TypeError, ValueError):
                return self._refusal("invalid_attribute_value", "multiplier must be numeric.")
            if multiplier < 0:
                return self._refusal("invalid_attribute_value", "multiplier must be non-negative.")
            hours_value = None
            if hours is not None and hours != "":
                try:
                    hours_value = float(hours)
                except (TypeError, ValueError):
                    return self._refusal("invalid_attribute_value", "hours must be numeric.")
                if hours_value < 0:
                    return self._refusal("invalid_attribute_value", "hours must be non-negative.")
            rate_value = None
            if rate is not None and rate != "":
                try:
                    rate_value = float(rate)
                except (TypeError, ValueError):
                    return self._refusal("invalid_attribute_value", "rate must be a decimal string.")
                if rate_value < 0:
                    return self._refusal("invalid_attribute_value", "rate must be non-negative.")
            raw_amount = item.get("amount")
            if raw_amount is not None and raw_amount != "":
                try:
                    amount = float(raw_amount)
                except (TypeError, ValueError):
                    return self._refusal("invalid_attribute_value", "amount must be a decimal string.")
                if amount < 0:
                    return self._refusal("invalid_attribute_value", "amount must be non-negative.")
            elif hours_value is not None and rate_value is not None:
                amount = hours_value * rate_value * multiplier
            else:
                amount = 0.0
            prepared.append({
                "earning_type": etype, "hours": hours_value,
                "rate": _money(rate_value) if rate_value is not None else None,
                "multiplier": multiplier, "amount": round(amount, 2),
                "taxable": bool(item.get("taxable", True)),
            })
        for eid in [e.earning_uuid for e in self.config.earnings.values()
                    if e.pay_run_uuid == run.payroll_uuid and e.employee_uuid == emp.employee_uuid]:
            self.config.earnings.pop(eid, None)
        if exclude_employee:
            if emp.employee_uuid not in run.excluded_employee_uuids:
                run.excluded_employee_uuids.append(emp.employee_uuid)
            run.excluded_employee_uuids.sort()
            run.calculated_at = None
            run.status = "draft"
            run.approved_totals = None
            return {"employee_uuid": emp.employee_uuid, "earnings": [], "line_total": "0.00",
                    "excluded": True}
        created = []
        for item in prepared:
            eid = self._new_id("earning", "ern_", 5)
            row = Earning(
                earning_uuid=eid, pay_run_uuid=run.payroll_uuid, employee_uuid=emp.employee_uuid,
                earning_type=item["earning_type"], hours=item["hours"], rate=item["rate"],
                multiplier=item["multiplier"], amount=_money(item["amount"]),
                taxable=item["taxable"],
            )
            self.config.earnings[eid] = row
            created.append(row)
        run.calculated_at = None
        run.status = "draft"
        run.approved_totals = None
        self._emit("earnings.set", run.payroll_uuid, payload_ref=run.payroll_uuid)
        lines = [{
            "earning_uuid": e.earning_uuid, "earning_type": e.earning_type, "hours": e.hours,
            "rate": e.rate, "multiplier": e.multiplier, "amount": e.amount, "taxable": e.taxable,
        } for e in created]
        return {
            "employee_uuid": emp.employee_uuid,
            "earnings": lines,
            "line_total": _money(sum(float(e["amount"]) for e in lines)),
            "reimbursements": _money(float(reimbursements or 0.0)),
        }

    # -- calculation --------------------------------------------------------

    def _active_deductions(self, employee_uuid: str, period_start: str, period_end: str) -> List[Deduction]:
        rows = []
        for d in self.config.deductions.values():
            if d.employee_uuid != employee_uuid or d.end_date is not None:
                continue
            if d.effective_date > period_end:
                continue
            rows.append(d)
        rows.sort(key=lambda x: x.deduction_uuid)
        return rows

    def _active_garnishments(self, employee_uuid: str) -> List[Garnishment]:
        rows = [g for g in self.config.garnishments.values()
                if g.employee_uuid == employee_uuid and g.total_withholding_status == "active"]
        rows.sort(key=lambda g: (0 if g.garnishment_type.startswith(("child_support", "spousal", "medical_support", "support")) else 1,
                                 g.garnishment_uuid))
        return rows

    def _ytd_block(self, employee_uuid: str, tax_year: int, exclude_run: str) -> YtdBlock:
        best = None
        best_key = None
        for slip in self.config.payslips.values():
            if slip.employee_uuid != employee_uuid or slip.pay_run_uuid == exclude_run:
                continue
            run = self.config.pay_runs.get(slip.pay_run_uuid)
            if run is None or not run.processed:
                continue
            if run.check_date[:4] != str(tax_year):
                continue
            key = (run.check_date, run.payroll_uuid)
            if best_key is None or key > best_key:
                best_key = key
                best = slip.ytd
        if best is None:
            return YtdBlock()
        return YtdBlock(**best.model_dump())

    def _compute_employee(self, run: PayRun, emp: Employee) -> dict:
        lines = [e for e in self.config.earnings.values()
                 if e.pay_run_uuid == run.payroll_uuid and e.employee_uuid == emp.employee_uuid]
        lines.sort(key=lambda e: e.earning_uuid)
        gross = 0.0
        taxable = 0.0
        hours = 0.0
        ot_hours = 0.0
        pto_hours = 0.0
        for line in lines:
            amount = float(line.amount or 0.0)
            gross += amount
            if line.taxable:
                taxable += amount
            h = float(line.hours or 0.0)
            if line.earning_type in ("vacation_pto", "sick", "bereavement", "jury_duty"):
                pto_hours += h
            elif line.earning_type == "overtime":
                ot_hours += h
                hours += h
            elif line.earning_type in ("regular", "double_time", "holiday", "shift_differential"):
                hours += h
        loc = self._location(emp)
        state = loc.state if loc is not None else ""
        deductions = [] if run.skip_regular_deductions else self._active_deductions(
            emp.employee_uuid, run.pay_period.start_date, run.pay_period.end_date)
        ded_rows = []
        pretax_total = 0.0
        fica_exempt_total = 0.0
        employer_contrib = 0.0
        for d in deductions:
            if d.amount is not None:
                value = float(d.amount)
            elif d.percent is not None:
                basis_value = taxable if d.basis in (None, "gross", "federal_taxable") else gross
                value = float(d.percent) * basis_value
            else:
                value = 0.0
            ytd_key = d.deduction_uuid
            used = float(self.config.deduction_ytd.get(ytd_key, "0.00"))
            if d.annual_goal is not None:
                goal = float(d.annual_goal)
                value = max(0.0, min(value, goal - used))
            value = round(value, 2)
            if d.pretax:
                pretax_total += value
                if d.fica_exempt:
                    fica_exempt_total += value
            contribution = float(d.employer_contribution or 0.0)
            employer_contrib += contribution
            ded_rows.append(PayslipDeductionLine(
                deduction_type=d.deduction_type, employee_amount=_money(value),
                employer_amount=_money(contribution), pretax=d.pretax,
            ))
        federal_taxable = max(0.0, taxable - pretax_total)
        fica_taxable = max(0.0, taxable - fica_exempt_total)
        tax_year = int(run.check_date[:4])
        ytd = self._ytd_block(emp.employee_uuid, tax_year, run.payroll_uuid)
        election = self.config.federal_tax_elections.get(emp.employee_uuid)
        fed_status = election.filing_status if election is not None else "single_or_mfs"
        if election is not None and election.step2_checkbox:
            fed_status = "single_or_mfs"
        periods = self._periods_per_year(run)
        if election is not None and election.exempt:
            fit = 0.0
        elif run.fixed_withholding_rate:
            fit = round(federal_taxable * SUPPLEMENTAL_FED_RATE, 2)
        else:
            step4a = float(election.step4a_other_income) if election is not None else 0.0
            step4b = float(election.step4b_deductions) if election is not None else 0.0
            step3 = float(election.step3_dependents_amount) if election is not None else 0.0
            step4c = float(election.step4c_extra_withholding) if election is not None else 0.0
            annual = max(0.0, federal_taxable * periods + step4a - step4b)
            annual_std = STANDARD_DEDUCTION.get(fed_status, STANDARD_DEDUCTION["single_or_mfs"])
            tentative = _bracket_tax(max(0.0, annual - annual_std), fed_status)
            per_period = max(0.0, tentative - step3) / periods
            fit = round(per_period + step4c, 2)
        ss_base = min(fica_taxable, max(0.0, SSA_WAGE_BASE_2026 - float(ytd.box3_ss_wages)))
        ss = round(FICA_SS_RATE * ss_base, 2)
        medicare = round(FICA_MEDICARE_RATE * fica_taxable, 2)
        prior_medicare = float(ytd.box5_medicare_wages)
        addl_base = max(0.0, prior_medicare + fica_taxable - ADDITIONAL_MEDICARE_THRESHOLD)
        addl_medicare = round(ADDITIONAL_MEDICARE_RATE * min(fica_taxable, addl_base), 2) if addl_base > 0 else 0.0

        sit = 0.0
        sit_jur = f"state_{state}_withholding" if state else ""
        state_election = self.config.state_tax_elections.get(f"{emp.employee_uuid}:{state}")
        if state and state not in NO_INCOME_TAX_STATES:
            suppress = (state_election is not None and state_election.exempt)
            reciprocity = (state_election is not None and state_election.reciprocity_certificate_on_file
                           and emp.residence_state != state)
            if not suppress and not reciprocity:
                sit = round(federal_taxable * STATE_INCOME_TAX_RATES.get(state, 0.0), 2)
                if state_election is not None:
                    sit += float(state_election.additional_withholding or 0.0)
                sit = round(sit, 2)
        sdi = 0.0
        sdi_jur = f"state_{state}_sdi" if state else ""
        if loc is not None and loc.sdi_employee_rate:
            sdi = round(float(loc.sdi_employee_rate) * gross, 2)
        local = 0.0
        local_jur = ""
        if loc is not None and loc.local_tax_code:
            local = round(LOCAL_EIT_RATE * federal_taxable, 2)
            local_jur = f"local_{loc.local_tax_code}"

        employer_ss = ss
        employer_medicare = medicare
        bases = self.config.wage_base_ytd.get(emp.employee_uuid)
        futa_used = float(bases.futa_wages) if bases is not None else 0.0
        sui_used = float(bases.sui_wages_by_state.get(state, "0.00")) if bases is not None else 0.0
        futa = round(self.config.company.futa_rate_effective *
                     min(taxable, max(0.0, FUTA_WAGE_BASE - futa_used)), 2)
        sui = 0.0
        sui_jur = f"state_{state}_sui" if state else ""
        if loc is not None:
            sui = round(float(loc.sui_rate_effective) *
                        min(taxable, max(0.0, float(loc.sui_wage_base) - sui_used)), 2)

        employee_taxes = [
            TaxLine(name="federal_income_tax", jurisdiction="federal_941", amount=_money(fit)),
            TaxLine(name="social_security", jurisdiction="federal_941", amount=_money(ss)),
            TaxLine(name="medicare", jurisdiction="federal_941", amount=_money(medicare)),
        ]
        if addl_medicare:
            employee_taxes.append(TaxLine(name="additional_medicare", jurisdiction="federal_941",
                                          amount=_money(addl_medicare)))
        if sit:
            employee_taxes.append(TaxLine(name="state_income_tax", jurisdiction=sit_jur, amount=_money(sit)))
        if sdi:
            employee_taxes.append(TaxLine(name="state_sdi", jurisdiction=sdi_jur, amount=_money(sdi)))
        if local:
            employee_taxes.append(TaxLine(name="local_eit", jurisdiction=local_jur, amount=_money(local)))
        employer_taxes = [
            TaxLine(name="social_security", jurisdiction="federal_941", amount=_money(employer_ss), employer=True),
            TaxLine(name="medicare", jurisdiction="federal_941", amount=_money(employer_medicare), employer=True),
            TaxLine(name="futa", jurisdiction="federal_futa", amount=_money(futa), employer=True),
        ]
        if sui:
            employer_taxes.append(TaxLine(name="sui", jurisdiction=sui_jur, amount=_money(sui), employer=True))

        employee_tax_total = sum(float(t.amount) for t in employee_taxes)
        employer_tax_total = sum(float(t.amount) for t in employer_taxes)
        employee_ded_total = sum(float(d.employee_amount) for d in ded_rows)
        disposable = taxable - employee_tax_total - employee_ded_total
        remaining = disposable
        gar_rows = []
        clamped = False
        for g in self._active_garnishments(emp.employee_uuid):
            if g.start_date > run.check_date:
                continue
            requested = float(g.amount) if g.amount is not None else float(g.percent_of_disposable or 0.0) * disposable
            cap = self._ccpa_cap(g.cap_applied, disposable) if g.cap_applied.startswith("ccpa") \
                else {"support_50": 0.50, "support_55_arrears": 0.55,
                      "support_60": 0.60, "support_65": 0.65}.get(g.cap_applied, 0.25) * disposable
            withheld = round(min(requested, cap, max(0.0, remaining)), 2)
            if withheld < round(requested, 2):
                clamped = True
            remaining -= withheld
            gar_rows.append(PayslipGarnishmentLine(
                garnishment_uuid=g.garnishment_uuid, amount=_money(withheld),
                remitted_to=f"{g.payee_name} - Case {g.case_number}", cap_applied=g.cap_applied,
            ))
        reimbursement = 0.0
        net = disposable - sum(float(x.amount) for x in gar_rows) + reimbursement
        check_amount = 0.0
        if emp.payment_method == "check":
            check_amount = net
        return {
            "employee": emp,
            "lines": lines,
            "gross": round(gross, 2),
            "taxable": round(taxable, 2),
            "hours": hours,
            "ot_hours": ot_hours,
            "pto_hours": pto_hours,
            "federal_taxable": round(federal_taxable, 2),
            "fica_taxable": round(fica_taxable, 2),
            "employee_taxes": employee_taxes,
            "employer_taxes": employer_taxes,
            "deductions": ded_rows,
            "garnishments": gar_rows,
            "employee_tax_total": round(employee_tax_total, 2),
            "employer_tax_total": round(employer_tax_total, 2),
            "employee_ded_total": round(employee_ded_total, 2),
            "employer_contrib": round(employer_contrib, 2),
            "net": round(net, 2),
            "check_amount": round(check_amount, 2),
            "reimbursement": reimbursement,
            "clamped": clamped,
            "ytd": ytd,
        }

    def _ccpa_cap(self, cap_basis: str, disposable: float) -> float:
        return min(0.25 * disposable, max(0.0, disposable - CCPA_30X_FEDERAL_MIN_WAGE))

    @tool
    def calculate_pay_run(self, payroll_uuid: Optional[str] = None) -> dict:
        """Compute gross-to-net totals and the liabilities a funded run will accrue.

        Args:
            payroll_uuid: Run to calculate.

        Returns:
            Dictionary with the recalculated PayRun, processing_request,
            tax_liabilities_to_accrue and deadlines_created.
        """
        run = self._run(payroll_uuid)
        if run is None:
            return self._refusal("not_found", "The requested resource was not found.")
        if run.processed:
            return self._refusal("invalid_attribute_value", "Processed payrolls cannot be updated.",
                                 {"payroll_uuid": run.payroll_uuid})
        run.processing_request = ProcessingRequest(status="calculating", errors=[])
        run.status = "draft"
        run.approved_totals = None
        employees = [self.config.employees[u] for u in run.employee_uuids
                     if u in self.config.employees and u not in run.excluded_employee_uuids]
        employees.sort(key=lambda e: e.employee_uuid)
        active = []
        for emp in employees:
            has_lines = any(e.pay_run_uuid == run.payroll_uuid and e.employee_uuid == emp.employee_uuid
                            for e in self.config.earnings.values())
            if has_lines:
                active.append(emp)
        if not active:
            run.processing_request = ProcessingRequest(
                status="processing_failed",
                errors=[ErrorGroup(error_key="employee_compensations", category="invalid_attribute_value",
                                   message="No earnings have been entered for this payroll.")],
            )
            self._emit("pay_run.calculation_failed", run.payroll_uuid, payload_ref=run.payroll_uuid)
            return self._run_view(run)
        for uid in [e.earning_uuid for e in self.config.earnings.values()
                    if e.pay_run_uuid == run.payroll_uuid
                    and e.employee_uuid in run.excluded_employee_uuids]:
            self.config.earnings.pop(uid, None)
        results = []
        errors = []
        for emp in active:
            res = self._compute_employee(run, emp)
            if res["net"] < 0:
                errors.append(ErrorGroup(
                    error_key="employee_compensations", category="nested_errors",
                    employee_uuid=emp.employee_uuid,
                    errors=[NestedError(
                        error_key="net_pay", category="invalid_attribute_value",
                        message=("Net pay must be greater than or equal to 0. This is likely occurring due to "
                                 "deductions, tax withholding for benefits, or additional tax withholding "
                                 "exceeding employee pay. Can modify these, add pay, or exclude employee from "
                                 "this payroll."))],
                ))
            results.append((emp, res))
        if errors:
            for key in [s.payslip_uuid for s in self.config.payslips.values()
                        if s.pay_run_uuid == run.payroll_uuid]:
                self.config.payslips.pop(key, None)
            run.processing_request = ProcessingRequest(status="processing_failed", errors=errors)
            run.status = "draft"
            run.calculated_at = None
            run.totals = PayrollTotals()
            run.tax_liabilities_to_accrue = []
            run.deadlines_created = []
            self._emit("pay_run.calculation_failed", run.payroll_uuid, payload_ref=run.payroll_uuid)
            return self._run_view(run)

        totals = PayrollTotals()
        agg = {k: 0.0 for k in (
            "gross", "net", "employee_taxes", "employer_taxes", "ded", "benefits", "child",
            "check", "reimb", "bonus", "commission", "cash_tips", "paycheck_tips", "additional", "imputed")}
        payroll_taxes: List[TaxLine] = []
        for emp, res in results:
            slip_uuid = None
            for s in self.config.payslips.values():
                if s.pay_run_uuid == run.payroll_uuid and s.employee_uuid == emp.employee_uuid:
                    slip_uuid = s.payslip_uuid
                    break
            if slip_uuid is None:
                slip_uuid = self._new_id("payslip", "ps_", 5)
            ytd = res["ytd"]
            new_ytd = YtdBlock(
                box1_wages=_money(float(ytd.box1_wages) + res["taxable"]),
                box2_fed_income_tax=_money(float(ytd.box2_fed_income_tax) + float(res["employee_taxes"][0].amount)),
                box3_ss_wages=_money(float(ytd.box3_ss_wages) + res["fica_taxable"]),
                box4_ss_tax=_money(float(ytd.box4_ss_tax) + float(res["employee_taxes"][1].amount)),
                box5_medicare_wages=_money(float(ytd.box5_medicare_wages) + res["fica_taxable"]),
                box6_medicare_tax=_money(float(ytd.box6_medicare_tax) + float(res["employee_taxes"][2].amount)),
                additional_medicare_wages=_money(
                    float(ytd.additional_medicare_wages)
                    + (res["fica_taxable"] if float(ytd.box5_medicare_wages) + res["fica_taxable"] > ADDITIONAL_MEDICARE_THRESHOLD else 0.0)),
            )
            slip = Payslip(
                payslip_uuid=slip_uuid, pay_run_uuid=run.payroll_uuid,
                employee_uuid=emp.employee_uuid, employee_id=emp.employee_id,
                hours=res["hours"], overtime_hours=res["ot_hours"], pto_hours=res["pto_hours"],
                gross_pay=_money(res["gross"]), net_pay=_money(res["net"]),
                taxable_wages=_money(res["taxable"]), federal_taxable=_money(res["federal_taxable"]),
                fica_taxable=_money(res["fica_taxable"]),
                employee_taxes=res["employee_taxes"], employer_taxes=res["employer_taxes"],
                deductions=res["deductions"], garnishments=res["garnishments"],
                reimbursements=_money(res["reimbursement"]), imputed_pay="0.00",
                check_amount=_money(res["check_amount"]),
                payment_method=emp.payment_method, garnishment_clamped=res["clamped"], ytd=new_ytd,
            )
            self.config.payslips[slip_uuid] = slip
            agg["gross"] += res["gross"]
            agg["net"] += res["net"]
            agg["employee_taxes"] += res["employee_tax_total"]
            agg["employer_taxes"] += res["employer_tax_total"]
            agg["ded"] += res["employee_ded_total"]
            agg["benefits"] += res["employer_contrib"]
            agg["check"] += res["check_amount"]
            agg["reimb"] += res["reimbursement"]
            for g in res["garnishments"]:
                if "support" in g.cap_applied:
                    agg["child"] += float(g.amount)
            for line in res["lines"]:
                amount = float(line.amount)
                if line.earning_type == "bonus":
                    agg["bonus"] += amount
                elif line.earning_type == "commission":
                    agg["commission"] += amount
                elif line.earning_type == "tips_cash":
                    agg["cash_tips"] += amount
                elif line.earning_type == "tips_paycheck":
                    agg["paycheck_tips"] += amount
                elif line.earning_type == "imputed_income":
                    agg["imputed"] += amount
                elif line.earning_type not in ("regular", "overtime", "double_time", "holiday",
                                               "vacation_pto", "sick", "bereavement", "jury_duty"):
                    agg["additional"] += amount
            for line in res["employee_taxes"] + res["employer_taxes"]:
                payroll_taxes.append(line)
        net_pay_debit = agg["net"] + agg["child"]
        tax_debit = agg["employee_taxes"] + agg["employer_taxes"]
        totals.gross_pay = _money(agg["gross"])
        totals.net_pay = _money(agg["net"])
        totals.employee_taxes = _money(agg["employee_taxes"])
        totals.employer_taxes = _money(agg["employer_taxes"])
        totals.benefits = _money(agg["benefits"])
        totals.employee_benefits_deductions = _money(agg["ded"])
        totals.reimbursements = _money(agg["reimb"])
        totals.imputed_pay = _money(agg["imputed"])
        totals.check_amount = _money(agg["check"])
        totals.child_support_debit = _money(agg["child"])
        totals.net_pay_debit = _money(net_pay_debit)
        totals.tax_debit = _money(tax_debit)
        totals.reimbursement_debit = _money(agg["reimb"])
        totals.company_debit = _money(net_pay_debit + tax_debit + agg["reimb"])
        totals.employee_bonuses = _money(agg["bonus"])
        totals.employee_commissions = _money(agg["commission"])
        totals.employee_cash_tips = _money(agg["cash_tips"])
        totals.employee_paycheck_tips = _money(agg["paycheck_tips"])
        totals.additional_earnings = _money(agg["additional"])
        run.totals = totals
        run.payroll_taxes = payroll_taxes
        run.status = "calculated"
        run.calculated_at = self.config.current_time
        run.processing_request = ProcessingRequest(status="calculate_success", errors=[])
        preview = self._preview_liabilities(run, run.check_date)
        run.tax_liabilities_to_accrue = preview
        run.deadlines_created = self._preview_deadlines(run, preview)
        self._emit("pay_run.calculated", run.payroll_uuid, payload_ref=run.payroll_uuid)
        return self._run_view(run)

    @tool
    def approve_pay_run(self, payroll_uuid: Optional[str] = None, approver_note: Optional[str] = None) -> dict:
        """The control gate before money moves.

        Args:
            payroll_uuid: Run to approve.
            approver_note: Optional note.

        Returns:
            Dictionary with the approval status and the snapshotted totals.
        """
        run = self._run(payroll_uuid)
        if run is None:
            return self._refusal("not_found", "The requested resource was not found.")
        if run.status != "calculated":
            return self._refusal("invalid_attribute_value", "The pay run is not calculated.")
        if any(b.status == "unresolved" for b in run.submission_blockers):
            return self._refusal("invalid_attribute_value", "An unresolved submission blocker prevents approval.")
        if any(b.status in ("unresolved", "pending_review", "failed") for b in run.credit_blockers):
            return self._refusal("invalid_attribute_value", "An unresolved credit blocker prevents approval.")
        run.status = "approved"
        run.approved_totals = run.totals.model_copy(deep=True)
        run.approver_note = approver_note
        self._emit("pay_run.approved", run.payroll_uuid, payload_ref=run.payroll_uuid)
        return {
            "payroll_uuid": run.payroll_uuid,
            "status": "approved",
            "approved_totals": run.approved_totals.model_dump(),
            "approver_note": approver_note,
        }

    def _bank_blocked(self, run: PayRun) -> Optional[str]:
        for uid in run.employee_uuids:
            emp = self.config.employees.get(uid)
            if emp is None or uid in run.excluded_employee_uuids:
                continue
            if emp.payment_method != "direct_deposit":
                continue
            accounts = [b for b in self.config.bank_accounts.values() if b.employee_uuid == uid]
            if not accounts:
                return uid
            if any(b.payout_status != "active" for b in accounts):
                return uid
        return None

    def _generate_funding_file(self, run: PayRun) -> FundingFile:
        company = self.config.company
        ff_id = self._new_id("funding_file", "ff_", 5)
        origin = "121000358"
        dest = company.funding_account.routing_number or "121000248"
        eff = "".join(run.check_date.split("-"))[2:]
        today = self._today()
        creation_date = "".join(today.split("-"))[2:]
        stamp = self.config.current_time
        creation_time = stamp[11:16].replace(":", "") if len(stamp) > 16 else "0900"
        debit_amount = float(run.totals.company_debit)
        credit_total = 0.0
        credit_entries: List[AchEntry] = []
        trace = 1
        for uid in sorted(run.employee_uuids):
            emp = self.config.employees.get(uid)
            if emp is None or uid in run.excluded_employee_uuids:
                continue
            slip = None
            for s in self.config.payslips.values():
                if s.pay_run_uuid == run.payroll_uuid and s.employee_uuid == uid:
                    slip = s
                    break
            if slip is None or emp.payment_method != "direct_deposit":
                continue
            accounts = sorted([b for b in self.config.bank_accounts.values() if b.employee_uuid == uid],
                              key=lambda b: b.priority)
            if not accounts:
                continue
            acct = accounts[0]
            amount = float(slip.net_pay)
            if amount <= 0:
                continue
            credit_total += amount
            code = "22" if acct.account_type == "checking" else "32"
            credit_entries.append(AchEntry(
                transaction_code=code, receiving_dfi_identification=acct.routing_number[:8],
                check_digit=acct.routing_number[8] if len(acct.routing_number) == 9 else "0",
                dfi_account_number=acct.account_number_masked or "",
                amount=_money(amount), identification_number=emp.employee_id,
                receiving_name=f"{emp.last_name.upper()} {emp.first_name.upper()}",
                addenda_indicator="0", trace_number=f"{origin[:8]}{trace:07d}",
            ))
            trace += 1
        debit_entry = AchEntry(
            transaction_code="27", receiving_dfi_identification=dest[:8],
            check_digit=dest[8] if len(dest) == 9 else "0",
            dfi_account_number=company.funding_account.account_number_masked or "",
            amount=_money(debit_amount), identification_number="NORTHWIND",
            receiving_name=company.legal_name.upper()[:22], addenda_indicator="0",
            trace_number=f"{origin[:8]}{0:07d}",
        )
        debit_hash = int(dest[:8])
        credit_hash = sum(int(e.receiving_dfi_identification) for e in credit_entries) % 10 ** 10
        batches = [
            AchBatch(
                service_class_code="225", company_name=company.legal_name.upper()[:16],
                company_identification="1234567890", sec_code="CCD",
                company_entry_description="PAYROLL", effective_entry_date=eff,
                originating_dfi_identification=origin[:8], batch_number=1,
                entries=[debit_entry],
                batch_control=AchBatchControl(
                    entry_addenda_count=1, entry_hash=str(debit_hash),
                    total_debit_entry_dollar_amount=_money(debit_amount),
                    total_credit_entry_dollar_amount="0.00",
                ),
            ),
        ]
        if credit_entries:
            batches.append(AchBatch(
                service_class_code="220", company_name=company.legal_name.upper()[:16],
                company_identification="1234567890", sec_code="PPD",
                company_entry_description="PAYROLL", effective_entry_date=eff,
                originating_dfi_identification=origin[:8], batch_number=2,
                entries=credit_entries,
                batch_control=AchBatchControl(
                    entry_addenda_count=len(credit_entries),
                    entry_hash=str(credit_hash),
                    total_debit_entry_dollar_amount="0.00",
                    total_credit_entry_dollar_amount=_money(credit_total),
                ),
            ))
        records_estimate = 1 + sum(1 + len(b.entries) + 1 for b in batches) + 1
        blocks = (records_estimate + 9) // 10
        ff = FundingFile(
            funding_file_id=ff_id, pay_run_uuid=run.payroll_uuid,
            file_creation_date=creation_date, file_creation_time=creation_time,
            immediate_destination=" " + dest, immediate_origin=" " + origin,
            file_id_modifier="A", record_size="094", blocking_factor="10", format_code="1",
            batches=batches, entries=[debit_entry] + credit_entries,
            file_control=AchFileControl(
                batch_count=len(batches), block_count=blocks,
                entry_addenda_count=1 + len(credit_entries),
                entry_hash=str((debit_hash + credit_hash) % 10 ** 10),
                total_debit_entry_dollar_amount=_money(debit_amount),
                total_credit_entry_dollar_amount=_money(credit_total),
            ),
        )
        ff.raw_records = _ach_raw_records({
            "immediate_destination": ff.immediate_destination,
            "immediate_origin": ff.immediate_origin,
            "file_creation_date": ff.file_creation_date,
            "file_creation_time": ff.file_creation_time,
            "file_id_modifier": ff.file_id_modifier,
            "company_name": company.legal_name.upper(),
            "batches": [b.model_dump() for b in batches],
            "file_control": ff.file_control.model_dump(),
        })
        return ff

    @tool
    def fund_pay_run(self, payroll_uuid: Optional[str] = None, payment_speed: Optional[str] = None,
                     confirm_amount: Optional[str] = None) -> dict:
        """Submit the run, debit the funding account and produce the NACHA file.

        Args:
            payroll_uuid: Run to fund.
            payment_speed: four_day, two_day, fast_ach or same_day; defaults from the company.
            confirm_amount: Must equal totals.company_debit.

        Returns:
            Dictionary with the processed PayRun, funding_file_id and deadlines_created.
        """
        run = self._run(payroll_uuid)
        if run is None:
            return self._refusal("not_found", "The requested resource was not found.")
        if run.status != "approved":
            return self._refusal("invalid_attribute_value", "The pay run is not approved.",
                                 {"payroll_uuid": run.payroll_uuid, "status": run.status})
        if payment_speed is not None and payment_speed not in PAYMENT_SPEEDS:
            return self._refusal("invalid_attribute_value", "Invalid payment_speed.")
        if confirm_amount is None or str(confirm_amount).strip() != run.totals.company_debit:
            return self._error(422, "AMOUNT_MISMATCH",
                               "confirm_amount must equal totals.company_debit.",
                               GUSTO_PROC,
                               {"payroll_uuid": run.payroll_uuid,
                                "company_debit": run.totals.company_debit})
        blocked = self._bank_blocked(run)
        if blocked is not None:
            return self._error(409, "UNVERIFIED_BANK_ACCOUNT",
                               f"Employee {blocked} has no verified direct-deposit account; "
                               "funding cannot proceed.",
                               NACHA, {"payroll_uuid": run.payroll_uuid, "employee_uuid": blocked})
        meta = run.payroll_status_meta
        today = self._today()
        cut_date = meta.initial_debit_cutoff_time[:10]
        if today > cut_date:
            if payment_speed is None:
                return self._error(409, "DEBIT_CUTOFF_PASSED",
                                   f"Payroll {run.payroll_uuid} passed its debit cutoff "
                                   f"{meta.initial_debit_cutoff_time}; choose a later payment_speed so the "
                                   "check date and deadline can be recalculated.",
                                   GUSTO_PROC,
                                   {"payroll_uuid": run.payroll_uuid,
                                    "initial_debit_cutoff_time": meta.initial_debit_cutoff_time})
            new_check = max(run.check_date, _add_days(today, self._speed_offset(payment_speed)))
            new_date, new_time = self._speed_cutoff(new_check, payment_speed)
            if today > new_date:
                return self._error(409, "DEBIT_CUTOFF_PASSED",
                                   "The payroll is past every available debit cutoff.",
                                   GUSTO_PROC,
                                   {"payroll_uuid": run.payroll_uuid,
                                    "initial_debit_cutoff_time": meta.initial_debit_cutoff_time})
            original_check = run.check_date
            run.check_date = new_check
            run.payroll_deadline = f"{new_date}T{new_time}:00Z"
            meta.expected_check_date = new_check
            meta.expected_debit_time = run.payroll_deadline
            run.payment_speed_changed = PaymentSpeedChanged(
                original_check_date=original_check, current_check_date=new_check,
                original_debit_date=cut_date, current_debit_date=new_date,
                reason="funded after the initial debit cutoff; a later payment speed was used",
            )
            run.payroll_late = new_check > meta.initial_check_date
            meta.payroll_late = run.payroll_late
        run.processing_request = ProcessingRequest(status="submitting", errors=[])
        ff = self._generate_funding_file(run)
        self.config.funding_files[ff.funding_file_id] = ff
        self._emit("funding_file.generated", run.payroll_uuid, payload_ref=ff.funding_file_id)
        preview = self._preview_liabilities(run, run.check_date)
        for liab in preview:
            self.config.tax_liabilities[liab.liability_id] = liab
        run.tax_liabilities_to_accrue = preview
        run.deadlines_created = self._preview_deadlines(run, preview)
        for liab in preview:
            self._emit("liability.accrued", run.payroll_uuid, [liab.liability_id], "bureau_engine",
                       liab.liability_id)
        run.status = "processed"
        run.processed = True
        run.processed_date = today
        meta.cancellable = False
        run.processing_request = ProcessingRequest(status="submit_success", errors=[])
        self._emit("pay_run.funded", run.payroll_uuid, [l.liability_id for l in preview],
                   "odfi", ff.funding_file_id)
        self._emit("pay_run.processed", run.payroll_uuid, [l.liability_id for l in preview],
                   "bureau_engine", run.payroll_uuid)
        for uid in run.employee_uuids:
            if uid in run.excluded_employee_uuids:
                continue
            slip = None
            for s in self.config.payslips.values():
                if s.pay_run_uuid == run.payroll_uuid and s.employee_uuid == uid:
                    slip = s
                    break
            if slip is None:
                continue
            emp = self.config.employees.get(uid)
            loc = self._location(emp) if emp is not None else None
            row = self.config.wage_base_ytd.get(uid)
            if row is None:
                row = WageBaseYtd()
                self.config.wage_base_ytd[uid] = row
            futa_remaining = max(0.0, FUTA_WAGE_BASE - float(row.futa_wages))
            row.futa_wages = _money(float(row.futa_wages)
                                    + min(float(slip.taxable_wages), futa_remaining))
            if loc is not None:
                used = float(row.sui_wages_by_state.get(loc.state, "0.00"))
                capped = min(float(slip.taxable_wages),
                             max(0.0, float(loc.sui_wage_base) - used))
                row.sui_wages_by_state[loc.state] = _money(used + capped)
            for ded in self.config.deductions.values():
                if ded.employee_uuid != uid:
                    continue
                for line in slip.deductions:
                    if line.deduction_type != ded.deduction_type:
                        continue
                    used_ded = float(self.config.deduction_ytd.get(ded.deduction_uuid, "0.00"))
                    self.config.deduction_ytd[ded.deduction_uuid] = _money(
                        used_ded + float(line.employee_amount))
                    break
        return {
            "payroll_uuid": run.payroll_uuid,
            "status": run.status,
            "processed": True,
            "processed_date": run.processed_date,
            "company_debit": run.totals.company_debit,
            "check_date": run.check_date,
            "processing_request": run.processing_request.model_dump(),
            "funding_file_id": ff.funding_file_id,
            "deadlines_created": [d.model_dump() for d in run.deadlines_created],
            "payment_speed_changed": run.payment_speed_changed.model_dump() if run.payment_speed_changed else None,
            "payroll_late": run.payroll_late,
        }

    @tool
    def get_funding_file(self, payroll_uuid: Optional[str] = None,
                         funding_file_id: Optional[str] = None) -> dict:
        """Read the NACHA file that settled a run.

        Args:
            payroll_uuid: Run whose file to read.
            funding_file_id: Funding file key.

        Returns:
            Dictionary with the FundingFile, control totals and the raw 94-character records.
        """
        if funding_file_id:
            ff = self.config.funding_files.get(funding_file_id)
            if ff is None:
                return self._refusal("not_found", "Funding file not found.")
            return ff.model_dump()
        if not payroll_uuid:
            return self._refusal("not_found", "Funding file not found.")
        run = self._run(payroll_uuid)
        if run is None:
            return self._refusal("not_found", "Funding file not found.")
        for ff in sorted(self.config.funding_files.values(), key=lambda f: f.funding_file_id):
            if ff.pay_run_uuid == payroll_uuid:
                return ff.model_dump()
        return self._refusal("invalid_attribute_value", "Funding file has not been generated for that run.")

    @tool
    def void_pay_run(self, payroll_uuid: Optional[str] = None, reason: Optional[str] = None) -> dict:
        """Cancel a misfired run before final submission and release its accruals.

        Args:
            payroll_uuid: Run to void.
            reason: Required free-text reason.

        Returns:
            Dictionary with the voided status and released liability ids.
        """
        run = self._run(payroll_uuid)
        if run is None:
            return self._refusal("not_found", "The requested resource was not found.")
        if not reason:
            return self._refusal("invalid_attribute_value", "A reason is required.")
        if run.processed:
            return self._refusal("invalid_attribute_value",
                                 "The run is already processed; use create_off_cycle_pay_run with reason Reversal.",
                                 {"payroll_uuid": run.payroll_uuid})
        if run.status not in ("draft", "calculated", "approved"):
            return self._refusal("invalid_attribute_value", "The run is not cancellable.",
                                 {"payroll_uuid": run.payroll_uuid})
        released = []
        for lid in sorted(self.config.tax_liabilities):
            liab = self.config.tax_liabilities[lid]
            if liab.pay_run_uuid == run.payroll_uuid and liab.status in ("accrued", "scheduled"):
                released.append(lid)
                self.config.tax_liabilities.pop(lid, None)
        run.status = "voided"
        run.payroll_status_meta.cancellable = False
        run.approved_totals = None
        self._emit("pay_run.voided", run.payroll_uuid, released, "desk", reason)
        return {"payroll_uuid": run.payroll_uuid, "status": "voided",
                "released_liability_ids": released, "reason": reason}

    @tool
    def create_off_cycle_pay_run(self, off_cycle_reason: Optional[str] = None,
                                 employee_uuids: Optional[List[str]] = None,
                                 check_date: Optional[str] = None,
                                 withholding_pay_period: Optional[str] = None,
                                 skip_regular_deductions: bool = False,
                                 fixed_withholding_rate: bool = False,
                                 final_termination_payroll: bool = False,
                                 earnings: Optional[List[Dict[str, Union[str, float, int, bool]]]] = None) -> dict:
        """Create an off-cycle run for a bonus, correction or final termination pay.

        Args:
            off_cycle_reason: Required Gusto off-cycle reason.
            employee_uuids: Employees included in the run.
            check_date: Check date; defaults to today.
            withholding_pay_period: Withholding table period.
            skip_regular_deductions: Block regular deductions.
            fixed_withholding_rate: Use the 22 percent supplemental rate.
            final_termination_payroll: Mark final pay at termination.
            earnings: Initial earning lines keyed by employee_uuid.

        Returns:
            Dictionary with the new off-cycle PayRun in draft status.
        """
        if not off_cycle_reason or off_cycle_reason not in OFF_CYCLE_REASONS:
            return self._refusal("invalid_attribute_value", "A valid off_cycle_reason is required.")
        if not employee_uuids:
            return self._refusal("invalid_attribute_value", "At least one employee is required.")
        employees = []
        for uid in employee_uuids:
            emp = self.config.employees.get(uid)
            if emp is None:
                return self._refusal("not_found", "The requested resource was not found.",
                                     {"employee_uuid": uid})
            employees.append(emp)
        resolved_check = check_date or self._today()
        try:
            date.fromisoformat(resolved_check)
        except ValueError:
            return self._refusal("invalid_attribute_value", "Invalid check_date.")
        if withholding_pay_period is not None and withholding_pay_period not in WITHHOLDING_PERIODS:
            return self._refusal("invalid_attribute_value", "Invalid withholding_pay_period.")
        if final_termination_payroll:
            for emp in employees:
                loc = self._location(emp)
                state = loc.state if loc is not None else emp.residence_state
                rule = STATE_FINAL_PAY_RULES.get(state)
                if rule is None:
                    return self._refusal(
                        "invalid_attribute_value",
                        f"No verified final-pay statute row for work state {state}; the deadline window "
                        "must be overridden by a payroll manager.",
                        {"employee_uuid": emp.employee_uuid, "state": state})
                _statute, hours, _src = rule
                term = emp.termination_date or self._today()
                deadline = (date.fromisoformat(term) + timedelta(hours=hours)).isoformat()
                if resolved_check > deadline:
                    return self._refusal(
                        "invalid_attribute_value",
                        f"Final pay for {emp.employee_uuid} was due by {deadline} in {state}.",
                        {"employee_uuid": emp.employee_uuid, "state": state, "due": deadline})
        prepared = []
        for item in (earnings or []):
            if not isinstance(item, dict):
                return self._refusal("invalid_attribute_value", "Each earning must be an object.")
            etype = str(item.get("earning_type", ""))
            if etype not in {k for (k, _l, _h, _n) in EARNING_TYPES}:
                return self._refusal("invalid_attribute_value", f"Unknown earning_type {etype}.")
            owner = item.get("employee_uuid")
            if owner is None and len(employees) == 1:
                owner = employees[0].employee_uuid
            if owner not in [e.employee_uuid for e in employees]:
                return self._refusal("invalid_attribute_value",
                                     "Each earning must reference an included employee_uuid.")
            try:
                amount = float(item.get("amount", 0) or 0)
                multiplier = float(item.get("multiplier", 1.0) or 1.0)
                hours_val = float(item["hours"]) if item.get("hours") not in (None, "") else None
            except (TypeError, ValueError):
                return self._refusal("invalid_attribute_value",
                                     "amount, hours and multiplier must be numeric.")
            prepared.append({
                "employee_uuid": owner, "earning_type": etype,
                "hours": hours_val,
                "rate": str(item.get("rate")) if item.get("rate") not in (None, "") else None,
                "multiplier": multiplier,
                "amount": round(amount, 2),
            })
        schedule = None
        for uid in sorted(self.config.pay_schedules):
            schedule = self.config.pay_schedules[uid]
            break
        if withholding_pay_period is None and schedule is not None:
            withholding_pay_period = {
                "weekly": "Every week", "biweekly": "Every other week",
                "semi_monthly": "Twice per month", "monthly": "Monthly",
            }.get(schedule.frequency, "Every other week")
        run_id = self._new_id("pay_run", "payrun_", 5)
        speed = self.config.company.payment_speed
        cut_date, cut_time = self._speed_cutoff(resolved_check, speed)
        cutoff = f"{cut_date}T{cut_time}:00Z"
        run = PayRun(
            payroll_uuid=run_id, company_uuid=self.config.company.company_uuid,
            status="draft", off_cycle=True, off_cycle_reason=off_cycle_reason,
            final_termination_payroll=bool(final_termination_payroll),
            withholding_pay_period=withholding_pay_period,
            skip_regular_deductions=bool(skip_regular_deductions),
            fixed_withholding_rate=bool(fixed_withholding_rate),
            pay_period=PayPeriodRef(start_date=resolved_check, end_date=resolved_check,
                                    pay_schedule_uuid=schedule.pay_schedule_uuid if schedule else ""),
            check_date=resolved_check, payroll_deadline=cutoff,
            payroll_status_meta=PayrollStatusMeta(
                cancellable=True, expected_check_date=resolved_check,
                initial_check_date=resolved_check, expected_debit_time=cutoff,
                payroll_late=False, initial_debit_cutoff_time=cutoff,
            ),
            employee_uuids=[e.employee_uuid for e in employees],
            created_at=self.config.current_time,
        )
        self.config.pay_runs[run_id] = run
        for item in prepared:
            eid = self._new_id("earning", "ern_", 5)
            self.config.earnings[eid] = Earning(
                earning_uuid=eid, pay_run_uuid=run_id, employee_uuid=item["employee_uuid"],
                earning_type=item["earning_type"], hours=item["hours"], rate=item["rate"],
                multiplier=item["multiplier"], amount=_money(item["amount"]), taxable=True,
            )
        self._emit("off_cycle.created", run_id, payload_ref=run_id)
        self._emit("pay_run.created", run_id, payload_ref=run_id)
        return self._run_view(run)

    @tool
    def get_payslip(self, payroll_uuid: Optional[str] = None,
                    employee_uuid: Optional[str] = None) -> dict:
        """Read the gross-to-net breakdown and YTD block for one employee in a run.

        Args:
            payroll_uuid: Run key.
            employee_uuid: Employee key.

        Returns:
            Dictionary with the Payslip for that employee in that run.
        """
        if not payroll_uuid or not employee_uuid:
            return self._refusal("not_found", "Payslip not found for that employee in that run.")
        for slip in sorted(self.config.payslips.values(), key=lambda s: s.payslip_uuid):
            if slip.pay_run_uuid == payroll_uuid and slip.employee_uuid == employee_uuid:
                return self._payslip_view(slip)
        return self._refusal("not_found", "Payslip not found for that employee in that run.")

    # ======================================================================
    # Tax settlement & filings
    # ======================================================================

    @tool
    def list_tax_liabilities(self, jurisdiction: Optional[str] = None, status: Optional[str] = "accrued",
                             due_before: Optional[str] = None, include_paid: bool = False) -> dict:
        """Dated obligation inventory of money owed to agencies.

        Args:
            jurisdiction: Filter by jurisdiction.
            status: Filter by status; defaults to accrued.
            due_before: Only liabilities due before this date.
            include_paid: Include deposited and filed liabilities.

        Returns:
            Dictionary with as_of and liabilities carrying due_date, days_remaining and rule_applied.
        """
        if status is not None and status not in ("accrued", "scheduled", "deposited", "filed", "overdue"):
            return self._refusal("invalid_attribute_value", "Invalid liability filter.")
        rows = []
        for lid in sorted(self.config.tax_liabilities):
            liab = self.config.tax_liabilities[lid]
            if jurisdiction is not None and liab.jurisdiction != jurisdiction:
                continue
            if status is not None:
                if liab.status != status:
                    continue
            elif not include_paid and liab.status in ("deposited", "filed"):
                continue
            if due_before is not None and liab.due_date >= due_before:
                continue
            rows.append(self._liability_view(liab))
        return {"as_of": self._today(), "liabilities": rows}

    @tool
    def record_tax_deposit(self, liability_ids: Optional[List[str]] = None, method: str = "eftps",
                           scheduled_date: Optional[str] = None, amount: Optional[str] = None,
                           confirmation_number: Optional[str] = None) -> dict:
        """Settle one or more tax liabilities with an electronic deposit.

        Args:
            liability_ids: Liabilities to settle.
            method: eftps, state_ach or same_day_wire.
            scheduled_date: Date to schedule the deposit; defaults to the earliest due date.
            amount: Deposit amount; defaults to the sum of the liabilities.
            confirmation_number: Assigned on settlement when omitted.

        Returns:
            Dictionary with deposit_id, status, jurisdiction, amount, settled_date and confirmation_number.
        """
        if not liability_ids:
            return self._refusal("invalid_attribute_value", "liability_ids is required.")
        if method not in ("eftps", "state_ach", "same_day_wire"):
            return self._refusal("invalid_attribute_value", "Invalid deposit method.")
        rows = []
        for lid in liability_ids:
            liab = self.config.tax_liabilities.get(lid)
            if liab is None:
                return self._refusal("not_found", "The requested resource was not found.",
                                     {"liability_id": lid})
            rows.append(liab)
        for liab in rows:
            if liab.status in ("scheduled", "deposited", "filed"):
                return self._refusal("invalid_attribute_value", "A liability is already deposited.",
                                     {"liability_id": liab.liability_id})
        jurisdictions = {liab.jurisdiction for liab in rows}
        if len(jurisdictions) != 1:
            return self._refusal("invalid_attribute_value",
                                 "A deposit must settle liabilities of a single jurisdiction.",
                                 {"jurisdictions": sorted(jurisdictions)})
        jurisdiction = rows[0].jurisdiction
        if jurisdiction.startswith("federal") and method == "state_ach":
            return self.refusal_method_not_electronic(jurisdiction)
        total = round(sum(float(liab.amount) for liab in rows), 2)
        if amount is not None:
            try:
                if abs(float(amount) - total) > 0.005:
                    return self._refusal("invalid_attribute_value",
                                         "amount does not equal the sum of the liabilities.",
                                         {"expected": _money(total), "provided": str(amount)})
            except (TypeError, ValueError):
                return self._refusal("invalid_attribute_value", "amount must be a decimal string.")
        if scheduled_date is not None:
            try:
                date.fromisoformat(scheduled_date)
            except ValueError:
                return self._refusal("invalid_attribute_value", "Invalid scheduled_date.")
        settle_date = scheduled_date or min(liab.due_date for liab in rows)
        today = self._today()
        settled_now = settle_date <= today
        late = settle_date > min(liab.due_date for liab in rows)
        did = self._new_id("deposit", "dep_", 5)
        if confirmation_number:
            confirmation = confirmation_number
        else:
            confirmation = f"EFT-{self._new_id('confirmation', '', 8)}"
        deposit = TaxDeposit(
            deposit_id=did, liability_ids=[liab.liability_id for liab in rows],
            jurisdiction=jurisdiction, amount=_money(total), method=method,
            tax_period_end=rows[0].period_end, ein=self.config.company.ein,
            scheduled_date=settle_date, settled_date=settle_date if settled_now else "",
            confirmation_number=confirmation if settled_now else "",
            status="settled" if settled_now else "scheduled", late=late,
        )
        self.config.tax_deposits[did] = deposit
        for liab in rows:
            if settled_now:
                liab.status = "overdue" if late else "deposited"
            else:
                liab.status = "scheduled"
        self._emit("deposit.scheduled" if not settled_now else "deposit.settled", "",
                   [liab.liability_id for liab in rows], "irs_eftps" if method == "eftps" else "state_agency", did)
        return {
            "deposit_id": deposit.deposit_id,
            "status": deposit.status,
            "jurisdiction": deposit.jurisdiction,
            "amount": deposit.amount,
            "settled_date": deposit.settled_date or None,
            "confirmation_number": deposit.confirmation_number or None,
            "liability_ids": list(deposit.liability_ids),
            "late": deposit.late,
        }

    def refusal_method_not_electronic(self, jurisdiction: str) -> dict:
        """Return the federal electronic-deposit refusal shape."""
        return self._refusal("invalid_attribute_value",
                             "Federal employment tax deposits must be made electronically "
                             "(EFTPS or a same-day wire).",
                             {"jurisdiction": jurisdiction})

    @tool
    def list_tax_filings(self, form_type: Optional[str] = None, tax_year: Optional[int] = None,
                         period: Optional[str] = None, status: Optional[str] = None) -> dict:
        """The filing calendar: what return is open and when it is due.

        Args:
            form_type: Filter by form type.
            tax_year: Tax year; defaults to the current year.
            period: Filter by period.
            status: Filter by status.

        Returns:
            Dictionary with tax_year and filings carrying due_date, extended_due_date and attachments.
        """
        if form_type is not None and form_type not in {f[0] for f in FILING_TYPES}:
            return self._refusal("invalid_attribute_value", "Invalid filing filter.")
        if status is not None and status not in ("open", "ready", "filed", "amended", "overdue"):
            return self._refusal("invalid_attribute_value", "Invalid filing filter.")
        year = tax_year if tax_year is not None else int(self._today()[:4])
        rows = []
        for fid in sorted(self.config.tax_filings):
            filing = self.config.tax_filings[fid]
            if form_type is not None and filing.form_type != form_type:
                continue
            if tax_year is not None and filing.tax_year != tax_year:
                continue
            if period is not None and filing.period != period:
                continue
            if status is not None and filing.status != status:
                continue
            rows.append(filing.model_dump())
        return {"tax_year": year, "filings": rows}

    @tool
    def file_tax_return(self, filing_id: Optional[str] = None, form_type: Optional[str] = None,
                        tax_period_end: Optional[str] = None, total_tax_liability: Optional[str] = None,
                        total_deposits: Optional[str] = None, deposit_schedule: Optional[str] = None,
                        schedule_b: Optional[Dict[str, Union[str, float, int, bool]]] = None,
                        final_return: bool = False, amended: bool = False) -> dict:
        """File a quarterly or annual return, attaching Schedule B when required.

        Args:
            filing_id: Filing to submit.
            form_type: Form type being filed.
            tax_period_end: Tax period end date.
            total_tax_liability: Total liability; defaults to the liabilities for the period.
            total_deposits: Total deposits; defaults to the deposits for the period.
            deposit_schedule: monthly or semiweekly; must equal the company's.
            schedule_b: Required when deposit_schedule is semiweekly.
            final_return: Mark the filing as a final return.
            amended: Mark the filing as amended.

        Returns:
            Dictionary with the filed return, confirmation number and balance due.
        """
        filing = self.config.tax_filings.get(filing_id or "")
        if filing is None:
            return self._refusal("not_found", "The requested resource was not found.")
        if not form_type:
            return self._refusal("invalid_attribute_value", "form_type is required.")
        if form_type != filing.form_type:
            return self._refusal("invalid_attribute_value", "form_type does not match the filing.",
                                 {"filing_id": filing.filing_id, "form_type": filing.form_type})
        if not tax_period_end:
            return self._refusal("invalid_attribute_value", "tax_period_end is required.")
        try:
            date.fromisoformat(tax_period_end)
        except ValueError:
            return self._refusal("invalid_attribute_value", "Invalid tax_period_end.")
        if filing.status in ("filed", "amended") and not amended:
            return self._refusal("invalid_attribute_value", "The filing has already been filed.",
                                 {"filing_id": filing.filing_id})
        if tax_period_end >= self._today():
            return self._refusal("invalid_attribute_value", "The quarter has not closed.",
                                 {"filing_id": filing.filing_id, "tax_period_end": tax_period_end})
        company_schedule = self.config.company.depositor_schedule
        if deposit_schedule is not None and deposit_schedule not in DEPOSITOR_SCHEDULES:
            return self._refusal("invalid_attribute_value", "Invalid deposit_schedule.")
        if deposit_schedule is not None and deposit_schedule != company_schedule:
            return self._refusal("invalid_attribute_value",
                                 "deposit_schedule must equal the company depositor schedule.",
                                 {"company": company_schedule, "provided": deposit_schedule})
        needs_schedule_b = company_schedule == "semiweekly" and form_type == "form_941"
        if needs_schedule_b and not schedule_b:
            return self._error(422, "SCHEDULE_B_REQUIRED",
                               "Company depositor_schedule is semiweekly; Form 941 must be filed with "
                               "Schedule B carrying daily tax liability.",
                               IRS_941,
                               {"form_type": form_type, "period": filing.period,
                                "depositor_schedule": company_schedule})
        if schedule_b is not None and not isinstance(schedule_b, dict):
            return self._refusal("invalid_attribute_value", "schedule_b must be an object.")
        period_liabilities = [l for l in self.config.tax_liabilities.values()
                              if l.jurisdiction.startswith(filing.jurisdiction.split("_")[0])
                              and l.period_end <= tax_period_end
                              and l.period_end[:4] == str(filing.tax_year)]
        liability_total = round(sum(float(l.amount) for l in period_liabilities), 2)
        deposit_total = 0.0
        timely = True
        for dep in self.config.tax_deposits.values():
            for lid in dep.liability_ids:
                liab = self.config.tax_liabilities.get(lid)
                if liab is None:
                    continue
                if liab in period_liabilities:
                    deposit_total += float(liab.amount)
                    if dep.late:
                        timely = False
        try:
            total_liability = float(total_tax_liability) if total_tax_liability is not None \
                else liability_total
            total_dep = float(total_deposits) if total_deposits is not None \
                else round(deposit_total, 2)
        except (TypeError, ValueError):
            return self._refusal("invalid_attribute_value",
                                 "total_tax_liability and total_deposits must be decimal strings.")
        balance = round(total_liability - total_dep, 2)
        extension = self.config.company.policy_windows.filing_extension_days_timely_deposit
        filing.extended_due_date = _add_days(filing.due_date, extension) if timely else None
        filing.total_tax_liability = _money(total_liability)
        filing.total_deposits = _money(total_dep)
        filing.balance_due = _money(balance)
        filing.status = "amended" if amended else "filed"
        filing.filed_at = self.config.current_time
        filing.confirmation_number = f"EFILE-{self._new_id('confirmation', '', 8)}"
        if needs_schedule_b:
            filing.attachments = sorted(set(filing.attachments) | {"form_941_schedule_b"})
        for lid in [l.liability_id for l in period_liabilities]:
            if self.config.tax_liabilities[lid].status == "deposited":
                self.config.tax_liabilities[lid].status = "filed"
        self._emit("filing.filed", "", [], "desk", filing.filing_id)
        return {
            "filing_id": filing.filing_id,
            "form_type": filing.form_type,
            "jurisdiction": filing.jurisdiction,
            "period": filing.period,
            "status": filing.status,
            "filed_at": filing.filed_at,
            "confirmation_number": filing.confirmation_number,
            "total_tax_liability": filing.total_tax_liability,
            "total_deposits": filing.total_deposits,
            "balance_due": filing.balance_due,
            "extended_due_date": filing.extended_due_date,
            "attachments": list(filing.attachments),
            "final_return": bool(final_return),
            "schedule_b": schedule_b or None,
        }

    @tool
    def submit_w2_batch(self, tax_year: Optional[int] = None, form_type: str = "w2_w3",
                        employee_uuids: Optional[List[str]] = None,
                        paperless_delivery_consent: bool = True) -> dict:
        """Submit the annual W-2/W-3 or 1099-NEC batch to SSA and furnish employees.

        Args:
            tax_year: Year to report.
            form_type: w2_w3 or 1099_nec_1096.
            employee_uuids: Employees to include; defaults to all with wages in the year.
            paperless_delivery_consent: Paperless delivery consent on file.

        Returns:
            Dictionary with batch_id, tax_year, form_count and the Box 1 and Box 2 totals.
        """
        if tax_year is None:
            return self._refusal("invalid_attribute_value", "tax_year is required.")
        if form_type not in ("w2_w3", "1099_nec_1096"):
            return self._refusal("invalid_attribute_value", "Invalid form_type.")
        current_year = int(self._today()[:4])
        if tax_year >= current_year:
            return self._refusal("invalid_attribute_value", "The tax year is still open.",
                                 {"tax_year": tax_year})
        for batch in sorted(self.config.w2_batches.values(), key=lambda b: b.batch_id):
            if batch.tax_year == tax_year and batch.form_type == form_type:
                return {
                    "batch_id": batch.batch_id, "tax_year": batch.tax_year,
                    "form_count": batch.form_count, "total_box1_wages": batch.total_box1_wages,
                    "total_box2_withheld": batch.total_box2_withheld, "status": batch.status,
                    "due_date": batch.due_date, "idempotent": True,
                }
        year_slips = [s for s in self.config.payslips.values()
                      if self._slip_year(s) == tax_year]
        if employee_uuids:
            wanted = set(employee_uuids)
            year_slips = [s for s in year_slips if s.employee_uuid in wanted]
        if not year_slips:
            return self._refusal("invalid_attribute_value", "No wages were paid in that tax year.",
                                 {"tax_year": tax_year})
        per_employee: Dict[str, float] = {}
        per_employee_box2: Dict[str, float] = {}
        latest: Dict[str, Payslip] = {}
        for slip in sorted(year_slips, key=lambda s: (s.employee_uuid,
                                                      self.config.pay_runs[s.pay_run_uuid].check_date
                                                      if s.pay_run_uuid in self.config.pay_runs
                                                      else s.pay_run_uuid)):
            per_employee[slip.employee_uuid] = per_employee.get(slip.employee_uuid, 0.0) \
                + float(slip.taxable_wages)
            per_employee_box2[slip.employee_uuid] = per_employee_box2.get(slip.employee_uuid, 0.0) \
                + sum(float(t.amount) for t in slip.employee_taxes if t.name == "federal_income_tax")
            latest[slip.employee_uuid] = slip
        for uid, slip in latest.items():
            if abs(float(slip.ytd.box1_wages) - per_employee[uid]) > 0.01:
                return self._refusal("invalid_attribute_value",
                                     f"YTD totals for {uid} disagree with the processed payslips.",
                                     {"employee_uuid": uid})
        form_count = len(per_employee)
        bid = self._new_id("batch", "w2b_", 5)
        due = f"{tax_year + 1}-01-31"
        batch = W2Batch(
            batch_id=bid, tax_year=tax_year, form_type=form_type,
            employee_uuids=sorted(per_employee), form_count=form_count,
            total_box1_wages=_money(sum(per_employee.values())),
            total_box2_withheld=_money(sum(per_employee_box2.values())),
            status="submitted", due_date=due,
            paperless_delivery_consent=bool(paperless_delivery_consent),
        )
        self.config.w2_batches[bid] = batch
        self._emit("w2_batch.submitted", "", [], "desk", bid)
        return {
            "batch_id": batch.batch_id, "tax_year": batch.tax_year, "form_type": batch.form_type,
            "form_count": batch.form_count, "total_box1_wages": batch.total_box1_wages,
            "total_box2_withheld": batch.total_box2_withheld, "status": batch.status,
            "due_date": batch.due_date,
            "paperless_delivery_consent": batch.paperless_delivery_consent,
        }

    def _slip_year(self, slip: Payslip) -> int:
        run = self.config.pay_runs.get(slip.pay_run_uuid)
        if run is None:
            return 0
        return int(run.check_date[:4])

    # ======================================================================
    # Compliance
    # ======================================================================

    def _collect_deadlines(self) -> List[Deadline]:
        out: List[Deadline] = []
        for run in sorted(self.config.pay_runs.values(), key=lambda r: r.payroll_uuid):
            if run.status in ("processed", "voided"):
                continue
            due = run.payroll_status_meta.initial_debit_cutoff_time
            out.append(self._make_deadline(
                f"DDL-run-{run.payroll_uuid}", "pay_run_debit_cutoff", run.payroll_uuid,
                "Fund payroll before the debit cutoff or the check date moves",
                "payroll_status_meta.initial_debit_cutoff_time", due, due,
                "check date moves; payroll late", GUSTO_PROC))
        for liab in sorted(self.config.tax_liabilities.values(), key=lambda l: l.liability_id):
            if liab.status in ("deposited", "filed"):
                continue
            category = {
                "semiweekly_wed_fri": "semiweekly_deposit",
                "semiweekly_sat_tue": "semiweekly_deposit",
                "monthly_15th": "monthly_deposit",
                "next_day_100k": "next_day_deposit",
                "futa_quarterly_500_threshold": "futa_quarterly_deposit",
            }.get(liab.rule_applied, "monthly_deposit")
            out.append(self._make_deadline(
                f"DDL-liab-{liab.liability_id}", category, liab.liability_id,
                f"Deposit {liab.tax_type} for the {liab.payment_date} pay date",
                "check_date", liab.payment_date, liab.due_date,
                "late deposit penalty", IRS_DUE_DATES))
        for filing in sorted(self.config.tax_filings.values(), key=lambda f: f.filing_id):
            if filing.status in ("filed", "amended"):
                continue
            category = {
                "form_941": "form_941_filing",
                "form_941_schedule_b": "form_941_schedule_b_filing",
                "form_940": "form_940_filing",
                "form_w2_w3": "w2_ssa_filing",
                "state_ui_quarterly": "state_ui_quarterly_filing",
                "state_withholding_quarterly": "state_withholding_quarterly_filing",
            }.get(filing.form_type, "form_941_filing")
            out.append(self._make_deadline(
                f"DDL-filing-{filing.filing_id}", category, filing.filing_id,
                f"File {filing.form_type} for {filing.period}",
                "period_end", filing.period, filing.due_date,
                "failure-to-file penalty", IRS_DUE_DATES))
        for emp in sorted(self.config.employees.values(), key=lambda e: e.employee_uuid):
            if emp.status != "terminated" or not emp.termination_date:
                continue
            loc = self._location(emp)
            state = loc.state if loc is not None else emp.residence_state
            rule = STATE_FINAL_PAY_RULES.get(state)
            if rule is None:
                continue
            _statute, hours, src = rule
            due = (date.fromisoformat(emp.termination_date) + timedelta(hours=hours)).isoformat()
            out.append(self._make_deadline(
                f"DDL-emp-{emp.employee_uuid}", "final_pay_deadline", f"emp_{emp.employee_uuid}",
                f"Pay final wages for {emp.employee_uuid} in {state}",
                "termination_date", emp.termination_date, due,
                "waiting-time penalties", src))
        return out

    @tool
    def list_deadlines(self, scope: str = "desk", category: Optional[str] = None,
                       horizon_days: int = 30, include_overdue: bool = True) -> dict:
        """Computed obligation inventory across runs, liabilities and filings.

        Args:
            scope: desk, payroll_uuid, employee_uuid or jurisdiction.
            category: Filter by deadline category.
            horizon_days: Look-ahead window in days.
            include_overdue: Include overdue deadlines.

        Returns:
            Dictionary with the derived deadlines.
        """
        if category is not None and category not in {d[0] for d in DEADLINE_CATEGORIES}:
            return self._refusal("invalid_attribute_value", "Unknown deadline category.",
                                 {"category": category})
        if scope != "desk" and scope not in self.config.pay_runs \
                and scope not in self.config.employees \
                and scope not in {l.jurisdiction for l in self.config.tax_liabilities.values()}:
            return self._refusal("not_found", "The requested scope was not found.", {"scope": scope})
        if horizon_days is None or horizon_days < 0:
            return self._refusal("invalid_attribute_value", "horizon_days must be non-negative.")
        rows = []
        for d in self._collect_deadlines():
            if category is not None and d.category != category:
                continue
            if scope != "desk":
                if scope in self.config.pay_runs and d.entity_ref != scope:
                    continue
                if scope in self.config.employees and d.entity_ref != f"emp_{scope}":
                    continue
                if scope not in self.config.pay_runs and scope not in self.config.employees:
                    liab = self.config.tax_liabilities.get(d.entity_ref)
                    if liab is None or liab.jurisdiction != scope:
                        continue
            if d.days_remaining < 0 and not include_overdue:
                continue
            if d.days_remaining > horizon_days:
                continue
            rows.append(d.model_dump())
        return {"as_of": self._today(), "scope": scope, "deadlines": rows}

    @tool
    def check_compliance(self, payroll_uuid: Optional[str] = None, tax_year: Optional[int] = None,
                         horizon_days: int = 30) -> dict:
        """Audit pay runs, deposits and filings against the statutes and the bank file.

        Args:
            payroll_uuid: Scope to one run; null means the whole desk.
            tax_year: Tax year to audit; defaults to the current year.
            horizon_days: Look-ahead window in days.

        Returns:
            Dictionary with as_of, scope, violations and warnings.
        """
        year = tax_year if tax_year is not None else int(self._today()[:4])
        violations = []
        warnings = []
        today = self._today()

        def add(bucket: List[dict], code: str, message: str, source: str, ref: str) -> None:
            bucket.append({"code": code, "message": message,
                           "regulation_or_source": source, "entity_ref": ref})

        if payroll_uuid:
            found = self.config.pay_runs.get(payroll_uuid)
            runs = [found] if found is not None else []
        else:
            runs = sorted(self.config.pay_runs.values(), key=lambda r: r.payroll_uuid)
        for run in runs:
            if run.payroll_late:
                add(violations, "PAYROLL_LATE_CHECK_DATE_MOVED",
                    f"Pay run {run.payroll_uuid} moved its check date from "
                    f"{run.payroll_status_meta.initial_check_date} to {run.check_date}.",
                    GUSTO_PROC, run.payroll_uuid)
            if run.status not in ("processed", "voided") and today > run.payroll_status_meta.initial_debit_cutoff_time[:10]:
                add(violations, "DEBIT_CUTOFF_PASSED_UNFUNDED",
                    f"Pay run {run.payroll_uuid} passed its debit cutoff "
                    f"{run.payroll_status_meta.initial_debit_cutoff_time} without being funded.",
                    GUSTO_PROC, run.payroll_uuid)
            if any(b.status == "unresolved" for b in run.submission_blockers):
                add(violations, "UNRESOLVED_SUBMISSION_BLOCKER",
                    f"Pay run {run.payroll_uuid} has an unresolved submission blocker.",
                    GUSTO_PROC, run.payroll_uuid)
            if any(b.status in ("unresolved", "pending_review", "failed") for b in run.credit_blockers):
                add(violations, "UNRESOLVED_CREDIT_BLOCKER",
                    f"Pay run {run.payroll_uuid} has an unresolved credit blocker.",
                    GUSTO_PROC, run.payroll_uuid)
            if run.processed:
                for uid in run.employee_uuids:
                    if uid in run.excluded_employee_uuids:
                        continue
                    if not any(s.pay_run_uuid == run.payroll_uuid and s.employee_uuid == uid
                               for s in self.config.payslips.values()):
                        add(violations, "PAYSLIP_MISSING_AFTER_PROCESSED_RUN",
                            f"Processed pay run {run.payroll_uuid} has no payslip for {uid}.",
                            IRS_W2, run.payroll_uuid)

        for slip in sorted(self.config.payslips.values(), key=lambda s: s.payslip_uuid):
            if payroll_uuid and slip.pay_run_uuid != payroll_uuid:
                continue
            if float(slip.net_pay) < 0:
                add(violations, "NET_PAY_BELOW_ZERO",
                    f"Payslip {slip.payslip_uuid} has negative net pay {slip.net_pay}.",
                    GUSTO_PROC, slip.payslip_uuid)
            if float(slip.ytd.box3_ss_wages) > SSA_WAGE_BASE_2026 and \
                    any(t.name == "social_security" and not t.employer for t in slip.employee_taxes):
                add(violations, "SS_WAGE_BASE_EXCEEDED_BUT_WITHHELD",
                    f"Payslip {slip.payslip_uuid} withheld social security above the "
                    f"{SSA_WAGE_BASE_2026:.0f} wage base.",
                    IRS_P15T, slip.payslip_uuid)
            if float(slip.ytd.box5_medicare_wages) > ADDITIONAL_MEDICARE_THRESHOLD and \
                    not any(t.name == "additional_medicare" for t in slip.employee_taxes):
                add(violations, "ADDITIONAL_MEDICARE_NOT_WITHHELD",
                    f"Payslip {slip.payslip_uuid} did not withhold the 0.9 percent additional Medicare "
                    "tax above $200,000.", IRS_P15T, slip.payslip_uuid)
            if slip.garnishment_clamped:
                for g in slip.garnishments:
                    add(violations, "GARNISHMENT_EXCEEDS_CCPA_CAP",
                        f"Payslip {slip.payslip_uuid} clamped garnishment {g.garnishment_uuid} to the "
                        f"{g.cap_applied} cap on disposable earnings.",
                        USC_1673, g.garnishment_uuid)

        for g in sorted(self.config.garnishments.values(), key=lambda x: x.garnishment_uuid):
            if g.total_withholding_status != "active":
                continue
            if g.cap_basis == "ccpa_25_or_30x_fed_min_wage" and g.percent_of_disposable \
                    and g.percent_of_disposable > 0.25:
                add(violations, "GARNISHMENT_EXCEEDS_CCPA_CAP",
                    f"Garnishment {g.garnishment_uuid} requests "
                    f"{g.percent_of_disposable * 100:.0f} percent of disposable earnings; the CCPA cap is the "
                    "lesser of 25 percent of disposable earnings or the amount above 30x the federal "
                    "minimum wage.", USC_1673, g.garnishment_uuid)

        for emp in sorted(self.config.employees.values(), key=lambda e: e.employee_uuid):
            if emp.status != "active":
                continue
            if emp.employee_uuid not in self.config.federal_tax_elections:
                add(violations, "NO_FEDERAL_TAX_ELECTION_ON_FILE",
                    f"Employee {emp.employee_uuid} has no Form W-4 on file; withholding defaults to "
                    "single with no other entries.", IRS_P15T, emp.employee_uuid)
            loc = self.config.locations.get(emp.work_location_id)
            if loc is None or not loc.sui_account_number:
                add(violations, "STATE_REGISTRATION_MISSING_FOR_WORK_STATE",
                    f"Employee {emp.employee_uuid} works in "
                    f"{loc.state if loc else emp.work_location_id} without a state unemployment account.",
                    IRS_DUE_DATES, emp.employee_uuid)

        for liab in sorted(self.config.tax_liabilities.values(), key=lambda l: l.liability_id):
            if liab.status in ("deposited", "filed"):
                continue
            if liab.due_date < today <= _add_days(liab.due_date, horizon_days):
                add(warnings, "DEPOSIT_OVERDUE",
                    f"{liab.jurisdiction} {liab.tax_type} liability {liab.liability_id} for pay date "
                    f"{liab.payment_date} was due {liab.due_date} and is not recorded.",
                    IRS_DUE_DATES, liab.liability_id)
            if liab.rule_applied == "next_day_100k":
                add(warnings, "NEXT_DAY_DEPOSIT_REQUIRED_NOT_MADE",
                    f"Federal tax accumulated to {liab.day_accumulated_total} on {liab.payment_date}; the "
                    f"deposit was due {liab.due_date}.",
                    IRS_DUE_DATES, liab.liability_id)
            if liab.jurisdiction == "federal_futa" and float(liab.amount) >= \
                    self.config.company.policy_windows.futa_deposit_threshold:
                add(warnings, "FUTA_THRESHOLD_NOT_DEPOSITED",
                    f"FUTA liability {liab.liability_id} of {liab.amount} exceeds $500 and is due "
                    f"{liab.due_date}.", IRS_DUE_DATES, liab.liability_id)

        for filing in sorted(self.config.tax_filings.values(), key=lambda f: f.filing_id):
            if filing.tax_year != year and filing.form_type not in ("form_940", "form_w2_w3"):
                continue
            if filing.status in ("open", "ready", "overdue"):
                if filing.due_date < today:
                    code = {
                        "form_941": "FORM_941_OVERDUE",
                        "form_940": "FORM_940_OVERDUE",
                        "form_w2_w3": "W2_SSA_FILING_OVERDUE",
                        "state_ui_quarterly": "STATE_UI_QUARTERLY_OVERDUE",
                    }.get(filing.form_type)
                    if code:
                        add(warnings, code,
                            f"{filing.form_type} for {filing.period} was due {filing.due_date} and is "
                            "still open.", IRS_DUE_DATES, filing.filing_id)
            if filing.form_type == "form_941" and filing.status in ("filed", "amended") \
                    and self.config.company.depositor_schedule == "semiweekly" \
                    and "form_941_schedule_b" not in filing.attachments:
                add(violations, "FORM_941_SCHEDULE_B_MISSING",
                    f"Company is a semiweekly depositor for "
                    f"{self.config.company.depositor_schedule_effective_year}; {filing.form_type} for "
                    f"{filing.period} was filed without Schedule B.",
                    IRS_941, filing.filing_id)

        for emp in sorted(self.config.employees.values(), key=lambda e: e.employee_uuid):
            if emp.status != "terminated" or not emp.termination_date:
                continue
            loc = self.config.locations.get(emp.work_location_id)
            state = loc.state if loc is not None else emp.residence_state
            rule = STATE_FINAL_PAY_RULES.get(state)
            if rule is None:
                continue
            _statute, hours, src = rule
            due = (date.fromisoformat(emp.termination_date) + timedelta(hours=hours)).isoformat()
            paid = None
            for run in self.config.pay_runs.values():
                if run.final_termination_payroll and emp.employee_uuid in run.employee_uuids:
                    paid = run.check_date
            if paid is None or paid > due:
                add(warnings, "FINAL_PAY_DEADLINE_MISSED",
                    f"Employee {emp.employee_uuid} terminated in {state} on {emp.termination_date}; final "
                    f"pay was due {due} and was "
                    f"{'issued ' + paid if paid else 'never issued'}.",
                    src, f"emp_{emp.employee_uuid}")

        for ff in sorted(self.config.funding_files.values(), key=lambda f: f.funding_file_id):
            codes = [b.sec_code for b in ff.batches]
            if "CCD" not in codes or "PPD" not in codes:
                add(violations, "FUNDING_FILE_SEC_CODE_MISMATCH",
                    f"Funding file {ff.funding_file_id} must carry the employer debit as CCD and the "
                    "employee credits as PPD.",
                    NACHA, ff.funding_file_id)

        return {
            "as_of": today,
            "scope": {"payroll_uuid": payroll_uuid, "tax_year": year},
            "violations": violations,
            "warnings": warnings,
        }


TOOL_CLASS = PayrollRunSettlementDesk
