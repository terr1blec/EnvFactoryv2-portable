from __future__ import annotations

import calendar
from datetime import date, datetime, timedelta
from typing import Dict, List, Optional

from pydantic import BaseModel, Field

from src.utils.decorator import tool


# ---------------------------------------------------------------- date helpers

def _parse_date(value: str) -> date:
    return datetime.strptime(value, "%Y-%m-%d").date()


def _fmt(d: date) -> str:
    return d.strftime("%Y-%m-%d")


def _add_months(d: date, months: int) -> date:
    total = d.year * 12 + (d.month - 1) + months
    year, month0 = divmod(total, 12)
    month = month0 + 1
    day = min(d.day, calendar.monthrange(year, month)[1])
    return date(year, month, day)


def _month_diff(start: date, end: date) -> int:
    return (end.year - start.year) * 12 + (end.month - start.month)


def _subtract_days(d: date, days: int) -> date:
    return d - timedelta(days=days)


# ---------------------------------------------------------------- frozen reference data

FDIC_AS_OF = "2026-08-17"

NEEDS_CATEGORIES = [
    "Housing (rent/mortgage)", "Utilities", "Groceries", "Transportation",
    "Health insurance & medical", "Minimum debt payments", "Car insurance",
    "Home/renters insurance", "Childcare", "Phone", "Internet", "Personal care essentials",
]

WANTS_CATEGORIES = [
    "Dining out", "Entertainment", "Subscriptions/streaming", "Travel/vacation",
    "Hobbies", "Clothing/shopping", "Gifts", "Gym/fitness",
]

SAVINGS_CATEGORIES = [
    "Emergency fund", "Retirement (401(k)/IRA)", "CD ladder", "I Bonds",
    "Other investments", "Sinking funds (car repair, home maintenance)",
]

CD_RATE_CARD = [
    {"institution": "Capital One 360", "term_months": 6, "apy": 0.0330, "min_deposit": 0.0, "source": "capitalone.com 360 CD disclosures (8/24/2026)"},
    {"institution": "Capital One 360", "term_months": 9, "apy": 0.0375, "min_deposit": 0.0, "source": "capitalone.com 360 CD disclosures (8/24/2026)"},
    {"institution": "Capital One 360", "term_months": 12, "apy": 0.0400, "min_deposit": 0.0, "source": "capitalone.com 360 CD disclosures (8/24/2026)"},
    {"institution": "Capital One 360", "term_months": 18, "apy": 0.0360, "min_deposit": 0.0, "source": "capitalone.com 360 CD disclosures (8/24/2026)"},
    {"institution": "Capital One 360", "term_months": 24, "apy": 0.0350, "min_deposit": 0.0, "source": "capitalone.com 360 CD disclosures (8/24/2026)"},
    {"institution": "Marcus", "term_months": 6, "apy": 0.0405, "min_deposit": 500.0, "source": "marcus.com / bankrate.com"},
    {"institution": "Marcus", "term_months": 9, "apy": 0.0410, "min_deposit": 500.0, "source": "marcus.com / bankrate.com"},
    {"institution": "Marcus", "term_months": 12, "apy": 0.0400, "min_deposit": 500.0, "source": "marcus.com / bankrate.com"},
    {"institution": "Marcus", "term_months": 18, "apy": 0.0430, "min_deposit": 500.0, "source": "marcus.com / bankrate.com"},
    {"institution": "Marcus", "term_months": 24, "apy": 0.0400, "min_deposit": 500.0, "source": "marcus.com / bankrate.com"},
    {"institution": "Synchrony", "term_months": 6, "apy": 0.0410, "min_deposit": 0.0, "source": "depositaccounts.com"},
    {"institution": "Synchrony", "term_months": 9, "apy": 0.0390, "min_deposit": 0.0, "source": "depositaccounts.com"},
    {"institution": "Synchrony", "term_months": 12, "apy": 0.0410, "min_deposit": 0.0, "source": "depositaccounts.com"},
    {"institution": "Synchrony", "term_months": 15, "apy": 0.0400, "min_deposit": 0.0, "source": "depositaccounts.com"},
    {"institution": "Synchrony", "term_months": 60, "apy": 0.0435, "min_deposit": 0.0, "source": "investopedia.com best-CD list"},
    {"institution": "Ally", "term_months": 3, "apy": 0.0270, "min_deposit": 0.0, "source": "fortune.com / bankrate.com"},
    {"institution": "Ally", "term_months": 6, "apy": 0.0350, "min_deposit": 0.0, "source": "fortune.com / bankrate.com"},
    {"institution": "Ally", "term_months": 9, "apy": 0.0375, "min_deposit": 0.0, "source": "fortune.com / bankrate.com"},
    {"institution": "Ally", "term_months": 12, "apy": 0.0385, "min_deposit": 0.0, "source": "bankrate.com"},
    {"institution": "Ally", "term_months": 36, "apy": 0.0350, "min_deposit": 0.0, "source": "ally.com"},
    {"institution": "EverBank", "term_months": 3, "apy": 0.0360, "min_deposit": 0.0, "source": "everbank.com"},
    {"institution": "EverBank", "term_months": 6, "apy": 0.0360, "min_deposit": 0.0, "source": "everbank.com"},
    {"institution": "EverBank", "term_months": 9, "apy": 0.0340, "min_deposit": 0.0, "source": "everbank.com"},
    {"institution": "EverBank", "term_months": 12, "apy": 0.0340, "min_deposit": 0.0, "source": "everbank.com"},
]

FDIC_NATIONAL_RATES = [
    {"product": "Savings", "national_rate": 0.0038, "rate_cap": 0.0438},
    {"product": "Interest Checking", "national_rate": 0.0007, "rate_cap": 0.0438},
    {"product": "Money Market", "national_rate": 0.0063, "rate_cap": 0.0438},
    {"product": "1 month CD", "national_rate": 0.0022, "rate_cap": 0.0529},
    {"product": "3 month CD", "national_rate": 0.0114, "rate_cap": 0.0535},
    {"product": "6 month CD", "national_rate": 0.0141, "rate_cap": 0.0553},
    {"product": "12 month CD", "national_rate": 0.0171, "rate_cap": 0.0565},
    {"product": "24 month CD", "national_rate": 0.0157, "rate_cap": 0.0589},
    {"product": "36 month CD", "national_rate": 0.0134, "rate_cap": 0.0596},
    {"product": "48 month CD", "national_rate": 0.0127, "rate_cap": 0.0596},
    {"product": "60 month CD", "national_rate": 0.0136, "rate_cap": 0.0609},
]

FDIC_CD_PRODUCT_BY_TERM = {
    1: "1 month CD", 3: "3 month CD", 6: "6 month CD", 12: "12 month CD",
    24: "24 month CD", 36: "36 month CD", 48: "48 month CD", 60: "60 month CD",
}

TREASURY_YIELDS = [
    {"tenor": "1M", "yield_pct": 0.0379},
    {"tenor": "1.5M", "yield_pct": 0.0378},
    {"tenor": "2M", "yield_pct": 0.0380},
    {"tenor": "3M", "yield_pct": 0.0387},
    {"tenor": "4M", "yield_pct": 0.0390},
    {"tenor": "6M", "yield_pct": 0.0396},
    {"tenor": "1Y", "yield_pct": 0.0404},
    {"tenor": "2Y", "yield_pct": 0.0424},
    {"tenor": "3Y", "yield_pct": 0.0431},
    {"tenor": "5Y", "yield_pct": 0.0441},
    {"tenor": "7Y", "yield_pct": 0.0455},
    {"tenor": "10Y", "yield_pct": 0.0470},
    {"tenor": "20Y", "yield_pct": 0.0521},
    {"tenor": "30Y", "yield_pct": 0.0523},
]

IBOND_RATE_HISTORY = [
    {"announcement_date": "2020-11-01", "fixed_rate": 0.0000, "semi_annual_inflation_rate": 0.0084, "composite_rate": 0.0168},
    {"announcement_date": "2021-05-01", "fixed_rate": 0.0000, "semi_annual_inflation_rate": 0.0177, "composite_rate": 0.0354},
    {"announcement_date": "2021-11-01", "fixed_rate": 0.0000, "semi_annual_inflation_rate": 0.0356, "composite_rate": 0.0712},
    {"announcement_date": "2022-05-01", "fixed_rate": 0.0000, "semi_annual_inflation_rate": 0.0481, "composite_rate": 0.0962},
    {"announcement_date": "2022-11-01", "fixed_rate": 0.0040, "semi_annual_inflation_rate": 0.0324, "composite_rate": 0.0689},
    {"announcement_date": "2023-05-01", "fixed_rate": 0.0090, "semi_annual_inflation_rate": 0.0169, "composite_rate": 0.0430},
    {"announcement_date": "2023-11-01", "fixed_rate": 0.0130, "semi_annual_inflation_rate": 0.0197, "composite_rate": 0.0527},
    {"announcement_date": "2024-05-01", "fixed_rate": 0.0130, "semi_annual_inflation_rate": 0.0148, "composite_rate": 0.0428},
    {"announcement_date": "2024-11-01", "fixed_rate": 0.0120, "semi_annual_inflation_rate": 0.0095, "composite_rate": 0.0311},
    {"announcement_date": "2025-05-01", "fixed_rate": 0.0110, "semi_annual_inflation_rate": 0.0143, "composite_rate": 0.0398},
    {"announcement_date": "2025-11-01", "fixed_rate": 0.0090, "semi_annual_inflation_rate": 0.0156, "composite_rate": 0.0403},
    {"announcement_date": "2026-05-01", "fixed_rate": 0.0090, "semi_annual_inflation_rate": 0.0167, "composite_rate": 0.0426},
]

HY_RATES = [
    {"institution": "Marcus", "apy": 0.0340},
    {"institution": "Ally", "apy": 0.0350},
    {"institution": "Capital One 360", "apy": 0.0380},
]

# (max term for tier, months of interest forfeited)
PENALTY_TIERS = {
    "Capital One 360": [(12, 3), (24, 6), (36, 6), (60, 6)],
    "Marcus": [(12, 3), (24, 6), (36, 6), (60, 6)],
    "Synchrony": [(12, 3), (24, 6), (36, 6), (60, 6)],
    "Ally": [(12, 3), (24, 6), (36, 6), (60, 12)],
    "EverBank": [(12, 3), (24, 6), (36, 6), (60, 6)],
}


# ---------------------------------------------------------------- database schema

class BudgetLine(BaseModel):
    """One monthly income or expense row used to compute budget totals."""
    id: str = Field(..., description="Auto-assigned row identifier, e.g. B-001")
    line_type: str = Field(..., description="income or expense")
    bucket: str = Field(default="needs", description="needs, wants, or savings for expenses; income for income lines")
    category: str = Field(..., description="Category from the 50/30/20 category list")
    description: str = Field(..., description="Free-text line item label")
    monthly_amount: float = Field(..., ge=0, description="Monthly amount in dollars, >= 0, 2 decimal places")
    notes: str = Field(default="", description="Optional free text")


class EmergencyFund(BaseModel):
    """Single-row emergency-fund state and the only surplus pool for CD/I Bond funding."""
    goal_months: int = Field(default=6, ge=3, le=6, description="Months of essential expenses to hold, 3-6 inclusive")
    target_amount: float = Field(default=0.0, ge=0, description="monthly_needs_expenses * goal_months")
    hy_account_balance: float = Field(default=0.0, ge=0, description="FDIC-insured high-yield savings balance in dollars")
    hy_apy: float = Field(default=0.034, ge=0, description="HYSA annual percentage yield from the frozen rate card")
    months_covered: float = Field(default=0.0, ge=0, description="hy_account_balance / monthly_needs_expenses")
    available_surplus: float = Field(default=0.0, description="hy_account_balance - target_amount; the only pool that may fund CDs/I Bonds")


class CdAccount(BaseModel):
    """A CD ladder rung with locked APY, monthly compounding, and early-withdrawal penalty tier."""
    rung_id: str = Field(..., description="Auto-assigned rung identifier, e.g. C-001")
    institution: str = Field(..., description="Bank or credit union from the frozen CD rate card")
    term_months: int = Field(..., ge=1, description="CD term in months")
    principal: float = Field(..., gt=0, description="Amount funded at opening")
    apy: float = Field(..., ge=0, description="Fixed APY locked at opening, decimal")
    issue_date: str = Field(..., description="Environment clock date when the rung is created")
    maturity_date: str = Field(..., description="issue_date plus term_months")
    status: str = Field(default="planned", description="planned, open, matured, or closed_early")
    projected_interest: float = Field(default=0.0, ge=0, description="Interest at maturity under monthly compounding")
    penalty_months: int = Field(default=0, ge=0, description="Months of interest forfeited on early withdrawal")
    funding_source: str = Field(default="surplus", description="Always surplus; the emergency fund is never a funding source")
    transferred_to_hysa: bool = Field(default=False, description="Internal flag: matured proceeds already credited to the HYSA")


class IBondHolding(BaseModel):
    """A Series I Savings Bond holding with issue-month rate lock and semiannual compounding."""
    bond_id: str = Field(..., description="Auto-assigned bond identifier, e.g. I-001")
    issue_month: str = Field(..., description="First day of the issue month, at or after the environment clock month")
    purchase_amount: float = Field(..., ge=25, description="Dollar amount purchased, >= 25.00")
    fixed_rate: float = Field(..., ge=0, description="Fixed rate locked from the announcement window covering the issue month")
    semi_annual_inflation_rate: float = Field(..., ge=0, description="Semiannual inflation rate used at issue; reset every 6 months")
    composite_rate: float = Field(..., ge=0, description="fixed + (2*semi) + (fixed*semi), floored at 0, rounded to 4 decimals")
    current_value: float = Field(..., ge=0, description="Penalty-adjusted current value; before 5 years it excludes the last 3 months of interest")
    status: str = Field(default="held", description="held, redeemed, or matured")
    held_months: int = Field(default=0, ge=0, description="Months elapsed since the issue month")
    annual_limit_used: float = Field(default=0.0, ge=0, description="Sum of purchase_amount for the bond's calendar year across all holdings")


class CdRateRow(BaseModel):
    """One CD rate-card row (institution x term x APY x min deposit)."""
    institution: str = Field(..., description="Institution name")
    term_months: int = Field(..., ge=1, description="CD term in months")
    apy: float = Field(..., ge=0, description="Annual percentage yield, decimal")
    min_deposit: float = Field(..., ge=0, description="Minimum deposit in dollars")
    source: str = Field(..., description="Published rate source")


class FdicRateRow(BaseModel):
    """One FDIC National Rates and Rate Caps row."""
    product: str = Field(..., description="Deposit product name")
    national_rate: float = Field(..., ge=0, description="National average rate, decimal")
    rate_cap: float = Field(..., ge=0, description="Rate cap, decimal")


class TreasuryYieldRow(BaseModel):
    """One Treasury Constant Maturity yield point."""
    tenor: str = Field(..., description="Tenor label, e.g. 3M, 1Y, 10Y")
    yield_pct: float = Field(..., ge=0, description="Constant maturity yield, decimal")


class IBondRateRow(BaseModel):
    """One Series I Savings Bond rate announcement."""
    announcement_date: str = Field(..., description="Announcement date, YYYY-MM-01")
    fixed_rate: float = Field(..., ge=0, description="Fixed rate, decimal")
    semi_annual_inflation_rate: float = Field(..., ge=0, description="Semiannual inflation rate, decimal")
    composite_rate: float = Field(..., ge=0, description="Composite rate for that issue window, decimal")


class HyRateRow(BaseModel):
    """One high-yield savings APY entry."""
    institution: str = Field(..., description="Institution name")
    apy: float = Field(..., ge=0, description="APY, decimal")


class RateSnapshot(BaseModel):
    """Frozen read-only rate reference data as of 2026-08-24."""
    as_of_date: str = Field(default="2026-08-24", description="Frozen snapshot date")
    cd_rates: List[CdRateRow] = Field(default_factory=lambda: [CdRateRow(**r) for r in CD_RATE_CARD], description="Section 6.2 CD rate card")
    fdic_national_rates: List[FdicRateRow] = Field(default_factory=lambda: [FdicRateRow(**r) for r in FDIC_NATIONAL_RATES], description="Section 6.3 FDIC National Rates and Rate Caps")
    treasury_yields: List[TreasuryYieldRow] = Field(default_factory=lambda: [TreasuryYieldRow(**r) for r in TREASURY_YIELDS], description="Section 6.6 Treasury Constant Maturity yields")
    ibond_rates: List[IBondRateRow] = Field(default_factory=lambda: [IBondRateRow(**r) for r in IBOND_RATE_HISTORY], description="Section 6.5 I Bond announcement history")
    hy_rates: List[HyRateRow] = Field(default_factory=lambda: [HyRateRow(**r) for r in HY_RATES], description="Section 6.7 HYSA APY by institution")


class BucketSummary(BaseModel):
    """One 50/30/20 bucket total with percentage-of-income and compliance flag."""
    total: float = Field(..., ge=0, description="Bucket monthly total")
    pct: float = Field(..., ge=0, description="Bucket total as a fraction of monthly income")
    flag: str = Field(..., description="ok, over_50%, over_30%, or under_20%")


class EmergencyFundSummary(BaseModel):
    """Emergency-fund section of the plan summary."""
    target_amount: float = Field(..., ge=0, description="Emergency-fund target amount")
    hy_account_balance: float = Field(..., ge=0, description="Current HYSA balance")
    months_covered: float = Field(..., ge=0, description="Months of essential expenses covered")
    available_surplus: float = Field(..., description="Balance above the target")
    readiness: bool = Field(..., description="True when months_covered >= goal_months")


class MaturityScheduleRow(BaseModel):
    """One CD rung on the ladder maturity schedule."""
    rung_id: str = Field(..., description="Rung identifier")
    maturity_date: str = Field(..., description="Maturity date")
    principal: float = Field(..., ge=0, description="Principal")
    projected_interest: float = Field(..., ge=0, description="Projected interest at maturity")


class CdLadderSummary(BaseModel):
    """CD ladder section of the plan summary."""
    principal: float = Field(..., ge=0, description="Total ladder principal")
    projected_interest: float = Field(..., ge=0, description="Total projected interest")
    maturity_schedule: List[MaturityScheduleRow] = Field(default_factory=list, description="Maturity schedule")


class IBondsSummary(BaseModel):
    """I Bond section of the plan summary."""
    principal: float = Field(..., ge=0, description="Total I Bond purchase principal")
    current_value: float = Field(..., ge=0, description="Total penalty-adjusted current value")
    redemption_value: float = Field(..., ge=0, description="Total current redemption value")


class PlanSummary(BaseModel):
    """Consolidated, non-editable plan deliverable."""
    as_of: str = Field(default="2026-08-24", description="Rate snapshot date")
    monthly_income: float = Field(default=0.0, ge=0, description="Total monthly income")
    monthly_expenses: float = Field(default=0.0, ge=0, description="Total monthly expenses")
    surplus: float = Field(default=0.0, description="Income minus expenses")
    monthly_essential_expenses: float = Field(default=0.0, ge=0, description="Total needs-bucket expenses")
    buckets: Dict[str, BucketSummary] = Field(default_factory=dict, description="Needs/wants/savings totals, percentages, and flags")
    emergency_fund: EmergencyFundSummary = Field(default_factory=EmergencyFundSummary, description="Emergency-fund summary")
    cd_ladder: CdLadderSummary = Field(default_factory=CdLadderSummary, description="CD ladder summary")
    ibonds: IBondsSummary = Field(default_factory=IBondsSummary, description="I Bond summary")
    total_low_risk_assets: float = Field(default=0.0, ge=0, description="HYSA balance plus CD rung balances plus I Bond current values")


class HouseholdSavingsPlannerState(BaseModel):
    """Top-level state model holding the complete household savings plan."""
    current_time: str = Field(default="2026-08-24", description="Environment clock date")
    budget_lines: List[BudgetLine] = Field(default_factory=list, description="Monthly budget lines")
    emergency_fund: EmergencyFund = Field(default_factory=EmergencyFund, description="Emergency-fund state")
    cd_ladder: List[CdAccount] = Field(default_factory=list, description="CD ladder rungs")
    ibond_holdings: List[IBondHolding] = Field(default_factory=list, description="I Bond holdings")
    rate_snapshot: RateSnapshot = Field(default_factory=RateSnapshot, description="Frozen rate snapshot")
    next_budget_id: int = Field(default=1, ge=1, description="Next budget line sequence number")
    next_cd_id: int = Field(default=1, ge=1, description="Next CD rung sequence number")
    next_ibond_id: int = Field(default=1, ge=1, description="Next I Bond sequence number")


DATABASE_SCHEMA = [
    BudgetLine, EmergencyFund, CdAccount, IBondHolding,
    CdRateRow, FdicRateRow, TreasuryYieldRow, IBondRateRow, HyRateRow, RateSnapshot,
    BucketSummary, EmergencyFundSummary, MaturityScheduleRow, CdLadderSummary, IBondsSummary,
    PlanSummary, HouseholdSavingsPlannerState,
]


# ---------------------------------------------------------------- environment class

class HouseholdSavingsPlanner:
    """Multi-sheet household budget and low-risk savings planner using frozen 2026-08-24 rates."""

    def __init__(self, config: dict):
        """Initialize the environment; ALL state lives in self.config."""
        self.config = HouseholdSavingsPlannerState(**config)

    # ------------------------------------------------------------ helpers

    @staticmethod
    def _norm(value: str) -> str:
        return (value or "").strip().lower()

    @staticmethod
    def _refuse(error: str, message: str) -> dict:
        return {"error": error, "message": message}

    @staticmethod
    def _composite(fixed: float, semi: float) -> float:
        return max(0.0, fixed + 2.0 * semi + fixed * semi)

    @staticmethod
    def _cd_monthly_rate(apy: float) -> float:
        return (1.0 + apy) ** (1.0 / 12.0) - 1.0

    @staticmethod
    def _cd_projected_interest(principal: float, apy: float, term_months: int) -> float:
        mr = (1.0 + apy) ** (1.0 / 12.0) - 1.0
        return round(principal * ((1.0 + mr) ** term_months - 1.0), 2)

    def _monthly_income(self) -> float:
        return round(sum(l.monthly_amount for l in self.config.budget_lines if l.line_type == "income"), 2)

    def _monthly_expenses(self) -> float:
        return round(sum(l.monthly_amount for l in self.config.budget_lines if l.line_type == "expense"), 2)

    def _monthly_needs(self) -> float:
        return round(sum(l.monthly_amount for l in self.config.budget_lines if l.line_type == "expense" and l.bucket == "needs"), 2)

    def _monthly_wants(self) -> float:
        return round(sum(l.monthly_amount for l in self.config.budget_lines if l.line_type == "expense" and l.bucket == "wants"), 2)

    def _monthly_savings(self) -> float:
        return round(sum(l.monthly_amount for l in self.config.budget_lines if l.line_type == "expense" and l.bucket == "savings"), 2)

    def _budget_totals(self) -> dict:
        income = self._monthly_income()
        expenses = self._monthly_expenses()
        return {"income": income, "expenses": expenses, "surplus": round(income - expenses, 2)}

    def _recompute_emergency_fund(self) -> None:
        ef = self.config.emergency_fund
        needs = self._monthly_needs()
        ef.target_amount = round(needs * ef.goal_months, 2)
        if needs > 0:
            ef.months_covered = round(ef.hy_account_balance / needs, 2)
        else:
            ef.months_covered = 0.0
        ef.available_surplus = round(ef.hy_account_balance - ef.target_amount, 2)

    def _find_budget_line(self, line_id: str) -> Optional[BudgetLine]:
        return next((l for l in self.config.budget_lines if l.id == line_id), None)

    def _find_rung(self, rung_id: str) -> Optional[CdAccount]:
        return next((r for r in self.config.cd_ladder if r.rung_id == rung_id), None)

    def _find_bond(self, bond_id: str) -> Optional[IBondHolding]:
        return next((b for b in self.config.ibond_holdings if b.bond_id == bond_id), None)

    def _find_cd_rate(self, institution: str, term_months: int) -> Optional[CdRateRow]:
        target = self._norm(institution)
        for row in self.config.rate_snapshot.cd_rates:
            if self._norm(row.institution) == target and row.term_months == term_months:
                return row
        return None

    def _penalty_for(self, institution: str, term_months: int) -> Optional[int]:
        target = self._norm(institution)
        for name, tiers in PENALTY_TIERS.items():
            if self._norm(name) == target:
                for upper, months in sorted(tiers, key=lambda t: t[0]):
                    if term_months <= upper:
                        return months
                return None
        return None

    def _line_dict(self, line: BudgetLine) -> dict:
        return {
            "id": line.id,
            "line_type": line.line_type,
            "bucket": line.bucket,
            "category": line.category,
            "description": line.description,
            "monthly_amount": line.monthly_amount,
            "notes": line.notes,
        }

    def _months_to_maturity(self, rung: CdAccount) -> int:
        if rung.status == "matured":
            return 0
        return max(0, _month_diff(_parse_date(self.config.current_time), _parse_date(rung.maturity_date)))

    def _rung_dict(self, rung: CdAccount) -> dict:
        return {
            "rung_id": rung.rung_id,
            "institution": rung.institution,
            "term_months": rung.term_months,
            "principal": rung.principal,
            "apy": rung.apy,
            "issue_date": rung.issue_date,
            "maturity_date": rung.maturity_date,
            "status": rung.status,
            "projected_interest": rung.projected_interest,
            "penalty_months": rung.penalty_months,
            "months_to_maturity": self._months_to_maturity(rung),
        }

    def _cd_maturity_value_for(self, rung: CdAccount) -> float:
        mr = self._cd_monthly_rate(rung.apy)
        return round(rung.principal * (1.0 + mr) ** rung.term_months, 2)

    def _cd_committed_principal(self, rung: CdAccount) -> float:
        if rung.status == "closed_early":
            return 0.0
        if rung.status == "matured" and rung.transferred_to_hysa:
            return 0.0
        return round(rung.principal, 2)

    def _cd_current_balance(self, rung: CdAccount) -> float:
        if rung.status == "closed_early":
            return 0.0
        if rung.status == "matured" and rung.transferred_to_hysa:
            return 0.0
        if rung.status == "planned":
            return round(rung.principal, 2)
        mr = self._cd_monthly_rate(rung.apy)
        if rung.status == "matured":
            months = rung.term_months
        else:
            months = max(0, min(_month_diff(_parse_date(rung.issue_date), _parse_date(self.config.current_time)), rung.term_months))
        return round(rung.principal * (1.0 + mr) ** months, 2)

    def _fdic_coverage_warnings(self) -> List[str]:
        totals: Dict[str, float] = {}
        for rung in self.config.cd_ladder:
            if rung.status == "closed_early":
                continue
            if rung.status == "matured" and rung.transferred_to_hysa:
                continue
            key = self._norm(rung.institution)
            totals[key] = round(totals.get(key, 0.0) + self._cd_committed_principal(rung), 2)
        warnings: List[str] = []
        for key in sorted(totals):
            if totals[key] > 250000.0:
                name = next((r.institution for r in self.config.cd_ladder if self._norm(r.institution) == key), key)
                warnings.append(f"total {name} rungs ${totals[key]:.2f} exceeds FDIC $250,000 coverage cap")
        return warnings

    def _ibond_announcement_for(self, issue_month: str) -> Optional[IBondRateRow]:
        target = _parse_date(issue_month)
        best = None
        for row in self.config.rate_snapshot.ibond_rates:
            ad = _parse_date(row.announcement_date)
            if ad <= target:
                if best is None or ad > _parse_date(best.announcement_date):
                    best = row
        if best is None:
            best = min(self.config.rate_snapshot.ibond_rates, key=lambda r: _parse_date(r.announcement_date))
        return best

    def _ibond_semi_rate(self, bond: IBondHolding, period: int, assumed_future_inflation: Optional[float] = None) -> float:
        rows = sorted(self.config.rate_snapshot.ibond_rates, key=lambda r: _parse_date(r.announcement_date))
        issue = _parse_date(bond.issue_month)
        idx = 0
        for i, row in enumerate(rows):
            if _parse_date(row.announcement_date) <= issue:
                idx = i
        current_period = bond.held_months // 6
        if assumed_future_inflation is not None and period > current_period:
            return assumed_future_inflation
        use_idx = min(idx + period, len(rows) - 1)
        return rows[use_idx].semi_annual_inflation_rate

    def _ibond_gross_value(self, bond: IBondHolding, months: int, assumed_future_inflation: Optional[float] = None) -> float:
        if months <= 0:
            return round(bond.purchase_amount, 2)
        value = bond.purchase_amount
        remaining = months
        period = 0
        while remaining > 0:
            semi = self._ibond_semi_rate(bond, period, assumed_future_inflation)
            composite = self._composite(bond.fixed_rate, semi)
            chunk = min(6, remaining)
            monthly_inc = value * (composite / 2.0) / 6.0
            value += chunk * monthly_inc
            remaining -= chunk
            period += 1
        return round(value, 2)

    def _ibond_redemption_value(self, bond: IBondHolding, months: int, assumed_future_inflation: Optional[float] = None) -> float:
        if months >= 60:
            return self._ibond_gross_value(bond, months, assumed_future_inflation)
        if months >= 3:
            return self._ibond_gross_value(bond, months - 3, assumed_future_inflation)
        return round(bond.purchase_amount, 2)

    def _bucket_summary(self) -> tuple:
        income = self._monthly_income()
        needs = self._monthly_needs()
        wants = self._monthly_wants()
        savings = self._monthly_savings()

        def pct(x: float) -> float:
            return round(x / income, 4) if income > 0 else 0.0

        needs_pct = pct(needs)
        wants_pct = pct(wants)
        savings_pct = pct(savings)
        buckets = {
            "needs": {"total": needs, "pct": needs_pct, "flag": "over_50%" if needs_pct > 0.50 else "ok"},
            "wants": {"total": wants, "pct": wants_pct, "flag": "over_30%" if wants_pct > 0.30 else "ok"},
            "savings": {"total": savings, "pct": savings_pct, "flag": "under_20%" if savings_pct < 0.20 else "ok"},
        }
        notes: List[str] = []
        if needs_pct > 0.50:
            notes.append(f"needs_pct {int(round(needs_pct * 100))}% exceeds 50% guideline")
        if wants_pct > 0.30:
            notes.append(f"wants_pct {int(round(wants_pct * 100))}% exceeds 30% guideline")
        if savings_pct < 0.20:
            notes.append(f"savings_pct {int(round(savings_pct * 100))}% is below 20% guideline")
        return buckets, notes

    # ------------------------------------------------------------ budget tools

    @tool
    def add_budget_line(self, line_type: str, bucket: str = "needs", category: str = "", description: str = "", monthly_amount: float = 0.0, notes: str = "") -> dict:
        """Add a monthly income or expense line and recompute budget totals.

        Args:
            line_type: income or expense.
            bucket: needs, wants, or savings for expenses; income for income lines.
            category: Category from the 50/30/20 category lists.
            description: Free-text label.
            monthly_amount: Monthly amount in dollars, >= 0.
            notes: Optional note.

        Returns:
            The created line and new monthly totals.
        """
        lt = self._norm(line_type)
        if lt not in ("income", "expense"):
            return self._refuse("INVALID_LINE_TYPE", f"line_type must be 'income' or 'expense', got '{line_type}'")
        try:
            amt = round(float(monthly_amount), 2)
        except (TypeError, ValueError):
            return self._refuse("INVALID_AMOUNT", "monthly_amount must be a non-negative number")
        if amt < 0:
            return self._refuse("INVALID_AMOUNT", "monthly_amount must be >= 0")
        cat = (category or "").strip()
        desc = (description or "").strip() or cat
        if lt == "income":
            bk = "income"
            if not cat:
                return self._refuse("INVALID_CATEGORY", "category is required for income lines")
        else:
            bk = self._norm(bucket)
            if bk not in ("needs", "wants", "savings"):
                return self._refuse("INVALID_BUCKET", f"bucket must be needs, wants, or savings for expense lines, got '{bucket}'")
            valid_cats = {"needs": NEEDS_CATEGORIES, "wants": WANTS_CATEGORIES, "savings": SAVINGS_CATEGORIES}[bk]
            match = next((c for c in valid_cats if c.lower() == cat.lower()), None)
            if match is None:
                return self._refuse("INVALID_CATEGORY", f"category '{category}' is not in the 50/30/20 category list for bucket {bk}")
            cat = match
        line_id = f"B-{self.config.next_budget_id:03d}"
        self.config.next_budget_id += 1
        line = BudgetLine(id=line_id, line_type=lt, bucket=bk, category=cat, description=desc, monthly_amount=amt, notes=notes or "")
        self.config.budget_lines.append(line)
        self._recompute_emergency_fund()
        return {"line": self._line_dict(line), "monthly_totals": self._budget_totals()}

    @tool
    def update_budget_line(self, line_id: str, line_type: Optional[str] = None, bucket: Optional[str] = None, category: Optional[str] = None, description: Optional[str] = None, monthly_amount: Optional[float] = None, notes: Optional[str] = None) -> dict:
        """Update an existing budget line and recompute budget totals.

        Args:
            line_id: Budget line id from get_budget.
            line_type: Optional new direction: income or expense.
            bucket: Optional new bucket.
            category: Optional new category from the 50/30/20 lists.
            description: Optional new label.
            monthly_amount: Optional new monthly amount.
            notes: Optional new note.

        Returns:
            The updated line and new monthly totals.
        """
        line = self._find_budget_line(line_id)
        if line is None:
            return self._refuse("NOT_FOUND", f"budget line {line_id} does not exist")
        new_lt = line.line_type if line_type is None else self._norm(line_type)
        if new_lt not in ("income", "expense"):
            return self._refuse("INVALID_LINE_TYPE", f"line_type must be 'income' or 'expense', got '{line_type}'")
        if new_lt == "income":
            new_bk = "income"
        else:
            new_bk = line.bucket if bucket is None else self._norm(bucket)
            if new_bk not in ("needs", "wants", "savings"):
                if new_bk == "income" and bucket is None:
                    new_bk = "needs"
                else:
                    return self._refuse("INVALID_BUCKET", f"bucket must be needs, wants, or savings for expense lines, got '{bucket}'")
        new_cat = line.category if category is None else (category or "").strip()
        if new_lt == "expense":
            valid_cats = {"needs": NEEDS_CATEGORIES, "wants": WANTS_CATEGORIES, "savings": SAVINGS_CATEGORIES}[new_bk]
            match = next((c for c in valid_cats if c.lower() == new_cat.lower()), None)
            if match is None:
                return self._refuse("INVALID_CATEGORY", f"category '{new_cat}' is not in the 50/30/20 category list for bucket {new_bk}")
            new_cat = match
        else:
            if not new_cat:
                return self._refuse("INVALID_CATEGORY", "category is required for income lines")
        if monthly_amount is None:
            new_amount = line.monthly_amount
        else:
            try:
                new_amount = round(float(monthly_amount), 2)
            except (TypeError, ValueError):
                return self._refuse("INVALID_AMOUNT", "monthly_amount must be a non-negative number")
        if new_amount < 0:
            return self._refuse("INVALID_AMOUNT", "monthly_amount must be >= 0")
        line.line_type = new_lt
        line.bucket = new_bk
        line.category = new_cat
        line.description = line.description if description is None else (description or "").strip()
        line.monthly_amount = new_amount
        line.notes = line.notes if notes is None else (notes or "")
        self._recompute_emergency_fund()
        return {"line": self._line_dict(line), "monthly_totals": self._budget_totals()}

    @tool
    def delete_budget_line(self, line_id: str) -> dict:
        """Remove a budget line and recompute all downstream monthly totals.

        Args:
            line_id: Budget line id from get_budget.

        Returns:
            The deleted id and new monthly totals.
        """
        line = self._find_budget_line(line_id)
        if line is None:
            return self._refuse("NOT_FOUND", f"budget line {line_id} does not exist")
        self.config.budget_lines = [l for l in self.config.budget_lines if l.id != line_id]
        self._recompute_emergency_fund()
        return {"deleted_id": line_id, "monthly_totals": self._budget_totals()}

    @tool
    def get_budget(self, bucket: Optional[str] = None) -> dict:
        """Return all budget lines, optionally filtered by bucket.

        Args:
            bucket: Optional filter: needs, wants, savings, or income.

        Returns:
            Filter metadata and the budget lines.
        """
        lines = self.config.budget_lines
        if bucket:
            target = self._norm(bucket)
            lines = [l for l in lines if self._norm(l.bucket) == target]
        return {"filter": {"bucket": bucket}, "lines": [self._line_dict(l) for l in lines]}

    @tool
    def summarize_budget(self) -> dict:
        """Summarize income, expenses, surplus, and 50/30/20 bucket compliance.

        Returns:
            Budget totals, bucket percentages and flags, and monthly essential expenses.
        """
        buckets, notes = self._bucket_summary()
        income = self._monthly_income()
        expenses = self._monthly_expenses()
        savings = self._monthly_savings()
        return {
            "monthly_income": income,
            "monthly_expenses": expenses,
            "monthly_savings": savings,
            "surplus": round(income - expenses, 2),
            "buckets": buckets,
            "monthly_essential_expenses": self._monthly_needs(),
            "notes": notes,
        }

    # ------------------------------------------------------------ emergency fund tools

    @tool
    def set_emergency_fund_goal(self, goal_months: int = 6, hy_account_balance: Optional[float] = None, hy_apy: Optional[float] = None) -> dict:
        """Set the emergency-fund goal and optionally the HYSA balance and APY.

        Args:
            goal_months: Months of essential expenses to hold, 3-6 inclusive.
            hy_account_balance: Optional new HYSA balance in dollars.
            hy_apy: Optional new HYSA APY from the frozen rate card, decimal.

        Returns:
            The recomputed emergency-fund status.
        """
        try:
            gm = int(goal_months)
        except (TypeError, ValueError):
            return self._refuse("GOAL_OUT_OF_RANGE", "goal_months must be between 3 and 6")
        if gm < 3 or gm > 6:
            return self._refuse("GOAL_OUT_OF_RANGE", "goal_months must be between 3 and 6")
        ef = self.config.emergency_fund
        if hy_account_balance is not None:
            try:
                bal = round(float(hy_account_balance), 2)
            except (TypeError, ValueError):
                return self._refuse("INVALID_AMOUNT", "hy_account_balance must be a non-negative number")
            if bal < 0:
                return self._refuse("INVALID_AMOUNT", "hy_account_balance must be >= 0")
            ef.hy_account_balance = bal
        if hy_apy is not None:
            try:
                apy = float(hy_apy)
            except (TypeError, ValueError):
                return self._refuse("INVALID_APY", "hy_apy must be a decimal rate between 0 and 1")
            if not (0.0 < apy < 1.0):
                return self._refuse("INVALID_APY", "hy_apy must be a decimal rate between 0 and 1")
            ef.hy_apy = apy
        ef.goal_months = gm
        self._recompute_emergency_fund()
        return {
            "goal_months": ef.goal_months,
            "target_amount": ef.target_amount,
            "hy_account_balance": ef.hy_account_balance,
            "hy_apy": ef.hy_apy,
            "months_covered": ef.months_covered,
            "available_surplus": ef.available_surplus,
            "readiness": ef.months_covered >= ef.goal_months,
        }

    @tool
    def get_emergency_fund_status(self) -> dict:
        """Observe the emergency-fund target, balance, coverage, and available surplus.

        Returns:
            The current emergency-fund status.
        """
        self._recompute_emergency_fund()
        ef = self.config.emergency_fund
        return {
            "goal_months": ef.goal_months,
            "target_amount": ef.target_amount,
            "hy_account_balance": ef.hy_account_balance,
            "months_covered": ef.months_covered,
            "available_surplus": ef.available_surplus,
            "readiness": ef.months_covered >= ef.goal_months,
        }

    # ------------------------------------------------------------ rate-checking tools

    @tool
    def get_cd_rates(self, term_months: Optional[int] = None, institution: Optional[str] = None) -> dict:
        """Check current CD rates by institution or term, with the FDIC benchmark.

        Args:
            term_months: Optional filter by CD term in months.
            institution: Optional filter by institution name.

        Returns:
            Matching rate-card rows and the matching FDIC national-rate row.
        """
        rows = self.config.rate_snapshot.cd_rates
        if institution:
            target = self._norm(institution)
            rows = [r for r in rows if self._norm(r.institution) == target]
        term = None
        if term_months is not None:
            try:
                term = int(term_months)
            except (TypeError, ValueError):
                term = term_months
            rows = [r for r in rows if r.term_months == term]
        rates = [
            {"institution": r.institution, "term_months": r.term_months, "apy": r.apy, "min_deposit": r.min_deposit, "source": r.source}
            for r in rows
        ]
        fdic = None
        if term is not None:
            product = FDIC_CD_PRODUCT_BY_TERM.get(term)
            if product:
                row = next((f for f in self.config.rate_snapshot.fdic_national_rates if f.product == product), None)
                if row is not None:
                    fdic = {"product": row.product, "national_rate": row.national_rate, "rate_cap": row.rate_cap, "as_of": FDIC_AS_OF}
        return {
            "as_of": self.config.rate_snapshot.as_of_date,
            "query": {"term_months": term_months, "institution": institution},
            "rates": rates,
            "fdic": fdic,
        }

    @tool
    def get_fdic_national_rates(self, product: Optional[str] = None) -> dict:
        """Check the frozen FDIC National Rates and Rate Caps table.

        Args:
            product: Optional filter: Savings, Interest Checking, Money Market, or a CD product.

        Returns:
            The FDIC table (optionally filtered) with its as-of date.
        """
        rows = self.config.rate_snapshot.fdic_national_rates
        if product:
            target = self._norm(product)
            rows = [r for r in rows if self._norm(r.product) == target or target in self._norm(r.product)]
        products = [{"product": r.product, "national_rate": r.national_rate, "rate_cap": r.rate_cap} for r in rows]
        return {"as_of": FDIC_AS_OF, "products": products}

    @tool
    def get_ibond_rates(self, announcement_date: Optional[str] = None) -> dict:
        """Check the current Series I Savings Bond rates and TreasuryDirect rules.

        Args:
            announcement_date: Optional announcement date (YYYY-MM-01); default is the latest.

        Returns:
            The announcement's rates, issue window, composite formula, and rule set.
        """
        rows = self.config.rate_snapshot.ibond_rates
        if announcement_date:
            target = (announcement_date or "").strip()
            row = next((r for r in rows if r.announcement_date == target), None)
            if row is None:
                return self._refuse("NOT_FOUND", f"no I Bond rate announcement for {target}")
        else:
            row = max(rows, key=lambda r: _parse_date(r.announcement_date))
        start = _parse_date(row.announcement_date)
        end = _subtract_days(_add_months(start, 6), 1)
        exact = self._composite(row.fixed_rate, row.semi_annual_inflation_rate)
        example = (
            f"{row.fixed_rate:.4f} + {2 * row.semi_annual_inflation_rate:.4f} + "
            f"{row.fixed_rate * row.semi_annual_inflation_rate:.7f} = {exact:.7f} -> {round(exact, 4) * 100:.2f}%"
        )
        return {
            "as_of": self.config.rate_snapshot.as_of_date,
            "issue_window": {"from": row.announcement_date, "to": _fmt(end)},
            "fixed_rate": row.fixed_rate,
            "semiannual_inflation_rate": row.semi_annual_inflation_rate,
            "composite_rate": round(exact, 4),
            "composite_formula": "fixed_rate + (2 * semiannual_inflation_rate) + (fixed_rate * semiannual_inflation_rate)",
            "example": example,
            "rules": {
                "minimum_purchase": 25.0,
                "annual_limit_per_ssn_electronic": 10000.0,
                "min_hold_months": 12,
                "penalty_months_under_5_years": 3,
                "maturity_years": 30,
                "earns_interest_from": "first day of issue month",
                "compounding": "semiannual",
                "rate_reset": "every 6 months from issue date",
                "state_tax": "exempt",
                "federal_tax": "taxable (may defer until redemption)",
            },
        }

    @tool
    def get_treasury_yields(self, tenor: Optional[str] = None) -> dict:
        """Check the Treasury Constant Maturity yield curve used as the risk-free benchmark.

        Args:
            tenor: Optional tenor filter, e.g. 3M, 1Y, 10Y.

        Returns:
            The CMT yields (optionally filtered) with their as-of date.
        """
        rows = self.config.rate_snapshot.treasury_yields
        if tenor:
            target = self._norm(tenor)
            rows = [r for r in rows if self._norm(r.tenor) == target]
        yields_out = [{"tenor": r.tenor, "yield": r.yield_pct} for r in rows]
        return {"as_of": self.config.rate_snapshot.as_of_date, "yields": yields_out}

    # ------------------------------------------------------------ CD ladder tools

    @tool
    def plan_cd_rung(self, institution: str, term_months: int, principal: float) -> dict:
        """Plan a ladder rung funded only from available_surplus.

        Args:
            institution: Institution from the frozen CD rate card.
            term_months: Term offered by the institution in the rate card.
            principal: Amount to fund, <= available_surplus.

        Returns:
            The new planned rung and the emergency-fund check.
        """
        try:
            term = int(term_months)
        except (TypeError, ValueError):
            return self._refuse("TERM_NOT_AVAILABLE", f"term {term_months} is not available for {institution}")
        try:
            amt = round(float(principal), 2)
        except (TypeError, ValueError):
            return self._refuse("INVALID_AMOUNT", "principal must be a positive number")
        if amt <= 0:
            return self._refuse("INVALID_AMOUNT", "principal must be > 0")
        rate = self._find_cd_rate(institution, term)
        if rate is None:
            return self._refuse("RATE_NOT_AVAILABLE", f"no {term}-month CD rate available for {institution} on the frozen rate card")
        penalty = self._penalty_for(rate.institution, term)
        if penalty is None:
            return self._refuse("TERM_NOT_AVAILABLE", f"no early-withdrawal penalty tier for a {term}-month {rate.institution} CD")
        self._recompute_emergency_fund()
        ef = self.config.emergency_fund
        if amt > ef.available_surplus:
            return self._refuse(
                "EXCEEDS_SURPLUS",
                f"principal {amt:.2f} exceeds available_surplus {ef.available_surplus:.2f}; emergency fund target {ef.target_amount:.2f} must remain untouched",
            )
        rung_id = f"C-{self.config.next_cd_id:03d}"
        self.config.next_cd_id += 1
        issue_date = self.config.current_time
        maturity_date = _fmt(_add_months(_parse_date(issue_date), term))
        projected = self._cd_projected_interest(amt, rate.apy, term)
        rung = CdAccount(
            rung_id=rung_id,
            institution=rate.institution,
            term_months=term,
            principal=amt,
            apy=rate.apy,
            issue_date=issue_date,
            maturity_date=maturity_date,
            status="planned",
            projected_interest=projected,
            penalty_months=penalty,
            funding_source="surplus",
        )
        self.config.cd_ladder.append(rung)
        self.config.emergency_fund.hy_account_balance = round(ef.hy_account_balance - amt, 2)
        self._recompute_emergency_fund()
        ef = self.config.emergency_fund
        return {
            "status": "ok",
            "rung": self._rung_dict(rung),
            "emergency_fund_check": {
                "target_amount": ef.target_amount,
                "hy_account_balance_after": ef.hy_account_balance,
                "available_surplus_after": ef.available_surplus,
                "emergency_fund_untouched": True,
            },
        }

    @tool
    def update_cd_rung(self, rung_id: str, institution: Optional[str] = None, term_months: Optional[int] = None, principal: Optional[float] = None) -> dict:
        """Correct a planned or open rung's institution, term, or principal.

        Args:
            rung_id: Rung id from plan_cd_rung or get_cd_ladder.
            institution: Optional new institution.
            term_months: Optional new term in months.
            principal: Optional new principal amount.

        Returns:
            The updated rung and the emergency-fund check.
        """
        rung = self._find_rung(rung_id)
        if rung is None:
            return self._refuse("NOT_FOUND", f"rung {rung_id} does not exist")
        if rung.status not in ("planned", "open"):
            return self._refuse("NOT_UPDATABLE", f"rung {rung_id} is {rung.status} and cannot be updated")
        new_inst = rung.institution if institution is None else (institution or "").strip()
        try:
            new_term = rung.term_months if term_months is None else int(term_months)
        except (TypeError, ValueError):
            return self._refuse("TERM_NOT_AVAILABLE", f"term {term_months} is not available for {new_inst}")
        try:
            new_principal = rung.principal if principal is None else round(float(principal), 2)
        except (TypeError, ValueError):
            return self._refuse("INVALID_AMOUNT", "principal must be a positive number")
        if new_principal <= 0:
            return self._refuse("INVALID_AMOUNT", "principal must be > 0")
        rate = self._find_cd_rate(new_inst, new_term)
        if rate is None:
            return self._refuse("RATE_NOT_AVAILABLE", f"no {new_term}-month CD rate available for {new_inst} on the frozen rate card")
        penalty = self._penalty_for(rate.institution, new_term)
        if penalty is None:
            return self._refuse("TERM_NOT_AVAILABLE", f"no early-withdrawal penalty tier for a {new_term}-month {rate.institution} CD")
        self._recompute_emergency_fund()
        ef = self.config.emergency_fund
        delta = round(new_principal - rung.principal, 2)
        if delta > 0 and delta > ef.available_surplus:
            return self._refuse("EXCEEDS_SURPLUS", f"principal increase {delta:.2f} exceeds available_surplus {ef.available_surplus:.2f}")
        if delta != 0:
            self.config.emergency_fund.hy_account_balance = round(ef.hy_account_balance - delta, 2)
        rung.institution = rate.institution
        rung.term_months = new_term
        rung.principal = new_principal
        rung.apy = rate.apy
        rung.maturity_date = _fmt(_add_months(_parse_date(rung.issue_date), new_term))
        rung.projected_interest = self._cd_projected_interest(new_principal, rate.apy, new_term)
        rung.penalty_months = penalty
        self._recompute_emergency_fund()
        ef = self.config.emergency_fund
        return {
            "rung_id": rung.rung_id,
            "institution": rung.institution,
            "term_months": rung.term_months,
            "principal": rung.principal,
            "apy": rung.apy,
            "issue_date": rung.issue_date,
            "maturity_date": rung.maturity_date,
            "projected_interest": rung.projected_interest,
            "penalty_months": rung.penalty_months,
            "status": rung.status,
            "emergency_fund_check": {
                "hy_account_balance_after": ef.hy_account_balance,
                "available_surplus_after": ef.available_surplus,
            },
        }

    @tool
    def get_cd_ladder(self, status: Optional[str] = None) -> dict:
        """Read the ladder's rungs, schedules, projected interest, and totals.

        Args:
            status: Optional filter by rung status: planned, open, matured, or closed_early.

        Returns:
            Ladder rungs, totals, and FDIC coverage warnings.
        """
        rungs = self.config.cd_ladder
        if status:
            target = self._norm(status)
            rungs = [r for r in rungs if self._norm(r.status) == target]
        ladder = []
        total_principal = 0.0
        total_interest = 0.0
        for rung in rungs:
            committed = self._cd_committed_principal(rung)
            total_principal = round(total_principal + committed, 2)
            if committed > 0:
                total_interest = round(total_interest + rung.projected_interest, 2)
            ladder.append(self._rung_dict(rung))
        return {
            "ladder": ladder,
            "totals": {"count": len(ladder), "principal": total_principal, "projected_interest": total_interest},
            "warnings": self._fdic_coverage_warnings(),
        }

    @tool
    def simulate_cd_early_withdrawal(self, rung_id: str, withdraw_at_month: int) -> dict:
        """Project the net proceeds of an early CD withdrawal without changing state.

        Args:
            rung_id: Rung id from get_cd_ladder.
            withdraw_at_month: Month of early withdrawal, 1 through term_months.

        Returns:
            Accrued interest, penalty, net proceeds, and the penalty-exceeds-interest flag.
        """
        rung = self._find_rung(rung_id)
        if rung is None:
            return self._refuse("NOT_FOUND", f"rung {rung_id} does not exist")
        try:
            month = int(withdraw_at_month)
        except (TypeError, ValueError):
            return self._refuse("MONTH_OUT_OF_RANGE", f"withdraw_at_month must be between 1 and {rung.term_months}")
        if month < 1 or month > rung.term_months:
            return self._refuse("MONTH_OUT_OF_RANGE", f"withdraw_at_month must be between 1 and {rung.term_months}")
        mr = self._cd_monthly_rate(rung.apy)
        accrued = round(rung.principal * ((1.0 + mr) ** month - 1.0), 2)
        raw_penalty = round(rung.penalty_months * rung.principal * (rung.apy / 12.0), 2)
        penalty = min(raw_penalty, accrued)
        net = round(rung.principal + accrued - penalty, 2)
        return {
            "rung_id": rung.rung_id,
            "withdraw_at_month": month,
            "accrued_interest": accrued,
            "penalty": penalty,
            "net_proceeds": net,
            "penalty_exceeds_interest": raw_penalty > accrued,
            "projected_status": "closed_early",
        }

    @tool
    def mature_cd(self, rung_id: str, renewal: str = "renew") -> dict:
        """Handle a matured rung by renewing at the current rate or transferring to the HYSA.

        Args:
            rung_id: Matured rung id from get_cd_ladder.
            renewal: renew or transfer_to_hysa; default renew.

        Returns:
            The action, proceeds, resulting rung, and emergency-fund check.
        """
        rung = self._find_rung(rung_id)
        if rung is None:
            return self._refuse("NOT_FOUND", f"rung {rung_id} does not exist")
        if rung.status != "matured":
            return self._refuse("NOT_MATURED", f"rung {rung_id} has not reached maturity_date")
        action = self._norm(renewal)
        if action not in ("renew", "transfer_to_hysa"):
            return self._refuse("INVALID_RENEWAL", "renewal must be 'renew' or 'transfer_to_hysa'")
        self._recompute_emergency_fund()
        if action == "transfer_to_hysa":
            if rung.transferred_to_hysa:
                return self._refuse("NOT_MATURED", f"rung {rung_id} funds have already been transferred to the HYSA")
            proceeds = self._cd_maturity_value_for(rung)
            self.config.emergency_fund.hy_account_balance = round(self.config.emergency_fund.hy_account_balance + proceeds, 2)
            rung.transferred_to_hysa = True
            self._recompute_emergency_fund()
            ef = self.config.emergency_fund
            return {
                "rung_id": rung.rung_id,
                "action": action,
                "proceeds": proceeds,
                "status": rung.status,
                "emergency_fund_check": {
                    "target_amount": ef.target_amount,
                    "hy_account_balance_after": ef.hy_account_balance,
                    "available_surplus_after": ef.available_surplus,
                },
            }
        if rung.transferred_to_hysa:
            return self._refuse("NOT_MATURED", f"rung {rung_id} funds have already been transferred to the HYSA")
        rate = self._find_cd_rate(rung.institution, rung.term_months)
        if rate is None:
            return self._refuse("RATE_NOT_AVAILABLE", f"no current {rung.term_months}-month rate for {rung.institution} on the frozen rate card")
        old_maturity = rung.maturity_date
        new_principal = self._cd_maturity_value_for(rung)
        rung.principal = new_principal
        rung.issue_date = old_maturity
        rung.maturity_date = _fmt(_add_months(_parse_date(old_maturity), rung.term_months))
        rung.apy = rate.apy
        rung.projected_interest = self._cd_projected_interest(rung.principal, rung.apy, rung.term_months)
        rung.penalty_months = self._penalty_for(rung.institution, rung.term_months) or 0
        rung.status = "open"
        rung.transferred_to_hysa = False
        ef = self.config.emergency_fund
        return {
            "rung_id": rung.rung_id,
            "action": action,
            "proceeds": new_principal,
            "rung": self._rung_dict(rung),
            "emergency_fund_check": {
                "target_amount": ef.target_amount,
                "hy_account_balance_after": ef.hy_account_balance,
                "available_surplus_after": ef.available_surplus,
            },
        }

    # ------------------------------------------------------------ I Bond tools

    @tool
    def purchase_ibond(self, purchase_amount: float, issue_month: Optional[str] = None) -> dict:
        """Buy an I Bond, lock the announcement-window rates, and enforce limits.

        Args:
            purchase_amount: Dollar amount to purchase, >= 25.00.
            issue_month: First day of issue month at or after the current month; default current month.

        Returns:
            The new bond and the emergency-fund check.
        """
        try:
            amount = round(float(purchase_amount), 2)
        except (TypeError, ValueError):
            return self._refuse("BELOW_MINIMUM", "purchase_amount must be a number")
        if amount < 25.0:
            return self._refuse("BELOW_MINIMUM", "purchase_amount must be at least $25.00")
        current = _parse_date(self.config.current_time)
        current_month_first = _fmt(date(current.year, current.month, 1))
        if issue_month is None:
            im = current_month_first
        else:
            im = (issue_month or "").strip()
            try:
                parsed_im = _parse_date(im)
            except ValueError:
                return self._refuse("INVALID_ISSUE_MONTH", f"issue_month '{issue_month}' is not a valid YYYY-MM-DD date")
            if parsed_im.day != 1:
                return self._refuse("INVALID_ISSUE_MONTH", "issue_month must be the first day of a month")
            if parsed_im < _parse_date(current_month_first):
                return self._refuse("INVALID_ISSUE_MONTH", "issue_month must be at or after the current month")
        year = im[:4]
        year_total = round(sum(b.purchase_amount for b in self.config.ibond_holdings if b.issue_month[:4] == year), 2)
        if year_total + amount > 10000.0:
            return self._refuse(
                "EXCEEDS_ANNUAL_LIMIT",
                f"purchase_amount {amount:.2f} would exceed the $10,000 annual per-SSN limit for {year}",
            )
        self._recompute_emergency_fund()
        available = self.config.emergency_fund.available_surplus
        if amount > available:
            target = self.config.emergency_fund.target_amount
            return self._refuse(
                "EXCEEDS_SURPLUS",
                f"purchase_amount {amount:.2f} exceeds available_surplus {available:.2f}; emergency fund target {target:.2f} must remain untouched",
            )
        row = self._ibond_announcement_for(im)
        if row is None:
            return self._refuse("RATE_NOT_AVAILABLE", f"no I Bond rate announcement covers issue month {im}")
        bond_id = f"I-{self.config.next_ibond_id:03d}"
        self.config.next_ibond_id += 1
        fixed = row.fixed_rate
        semi = row.semi_annual_inflation_rate
        composite = round(self._composite(fixed, semi), 4)
        new_year_total = round(year_total + amount, 2)
        bond = IBondHolding(
            bond_id=bond_id,
            issue_month=im,
            purchase_amount=amount,
            fixed_rate=fixed,
            semi_annual_inflation_rate=semi,
            composite_rate=composite,
            current_value=amount,
            status="held",
            held_months=0,
            annual_limit_used=new_year_total,
        )
        self.config.ibond_holdings.append(bond)
        for b in self.config.ibond_holdings:
            if b.issue_month[:4] == year:
                b.annual_limit_used = new_year_total
        self.config.emergency_fund.hy_account_balance = round(self.config.emergency_fund.hy_account_balance - amount, 2)
        self._recompute_emergency_fund()
        ef = self.config.emergency_fund
        return {
            "bond": {
                "bond_id": bond.bond_id,
                "issue_month": bond.issue_month,
                "purchase_amount": bond.purchase_amount,
                "fixed_rate": bond.fixed_rate,
                "semi_annual_inflation_rate": bond.semi_annual_inflation_rate,
                "composite_rate": bond.composite_rate,
                "current_value": bond.current_value,
                "status": bond.status,
                "held_months": bond.held_months,
                "annual_limit_used": bond.annual_limit_used,
            },
            "emergency_fund_check": {
                "target_amount": ef.target_amount,
                "hy_account_balance_after": ef.hy_account_balance,
                "available_surplus_after": ef.available_surplus,
                "emergency_fund_untouched": True,
            },
        }

    @tool
    def get_ibond_holdings(self) -> dict:
        """Read I Bond holdings, current values, redeemability, and annual limit usage.

        Returns:
            Holdings list and per-calendar-year annual limit usage.
        """
        for bond in self.config.ibond_holdings:
            bond.current_value = self._ibond_redemption_value(bond, bond.held_months)
        yearly: Dict[str, float] = {}
        for bond in self.config.ibond_holdings:
            year = bond.issue_month[:4]
            yearly[year] = round(yearly.get(year, 0.0) + bond.purchase_amount, 2)
        for bond in self.config.ibond_holdings:
            bond.annual_limit_used = yearly.get(bond.issue_month[:4], 0.0)
        holdings = []
        for bond in self.config.ibond_holdings:
            holdings.append({
                "bond_id": bond.bond_id,
                "issue_month": bond.issue_month,
                "purchase_amount": bond.purchase_amount,
                "fixed_rate": bond.fixed_rate,
                "composite_rate": round(self._composite(bond.fixed_rate, bond.semi_annual_inflation_rate), 4),
                "held_months": bond.held_months,
                "current_value": bond.current_value,
                "redeemable": bond.held_months >= 12 and bond.status != "redeemed",
                "status": bond.status,
                "annual_limit_used": bond.annual_limit_used,
            })
        return {"holdings": holdings, "annual_limit_usage": {y: yearly[y] for y in sorted(yearly)}}

    @tool
    def project_ibond_value(self, bond_id: str, months_out: int, assumed_future_inflation_rate: Optional[float] = None) -> dict:
        """Project an I Bond's month-by-month value and redemption value.

        Args:
            bond_id: Bond id from get_ibond_holdings.
            months_out: Months ahead to project, 1 through 360 - held_months.
            assumed_future_inflation_rate: Optional constant future semiannual inflation rate.

        Returns:
            The projection schedule with an explicit assumption label.
        """
        bond = self._find_bond(bond_id)
        if bond is None:
            return self._refuse("NOT_FOUND", f"bond {bond_id} does not exist")
        try:
            n = int(months_out)
        except (TypeError, ValueError):
            return self._refuse("MONTH_OUT_OF_RANGE", "months_out must be a positive integer")
        max_out = 360 - bond.held_months
        if n < 1 or n > max_out:
            return self._refuse("MONTH_OUT_OF_RANGE", f"months_out must be between 1 and {max_out}")
        if assumed_future_inflation_rate is not None:
            try:
                assumption = float(assumed_future_inflation_rate)
            except (TypeError, ValueError):
                return self._refuse("INVALID_RATE", "assumed_future_inflation_rate must be a decimal rate")
            label = f"future semiannual inflation assumed constant at {assumption:.4f}"
        else:
            assumption = bond.semi_annual_inflation_rate
            label = f"future semiannual inflation held at {assumption:.4f} (latest announced)"
        schedule = []
        start = bond.held_months
        for m in range(start + 1, start + n + 1):
            gross = self._ibond_gross_value(bond, m, assumption)
            redemption = self._ibond_redemption_value(bond, m, assumption)
            penalty = 3 if m < 60 else 0
            schedule.append({
                "month": m,
                "date": _fmt(_add_months(_parse_date(bond.issue_month), m)),
                "value": gross,
                "redemption_value": redemption,
                "penalty_months": penalty,
            })
        return {
            "bond_id": bond.bond_id,
            "issue_month": bond.issue_month,
            "purchase_amount": bond.purchase_amount,
            "fixed_rate": bond.fixed_rate,
            "composite_rate_at_issue": round(self._composite(bond.fixed_rate, bond.semi_annual_inflation_rate), 4),
            "assumption": label,
            "projection_months": schedule,
        }

    @tool
    def redeem_ibond(self, bond_id: str) -> dict:
        """Redeem a held I Bond after the 12-month lockup and credit the proceeds.

        Args:
            bond_id: Bond id from get_ibond_holdings.

        Returns:
            The redemption value, penalty months, and emergency-fund check.
        """
        bond = self._find_bond(bond_id)
        if bond is None:
            return self._refuse("NOT_FOUND", f"bond {bond_id} does not exist")
        if bond.status == "redeemed":
            return self._refuse("ALREADY_REDEEMED", f"bond {bond_id} has already been redeemed")
        if bond.held_months < 12:
            return self._refuse("LOCKUP_NOT_EXPIRED", f"bond {bond_id} must be held at least 12 months before redemption")
        redemption_value = self._ibond_redemption_value(bond, bond.held_months)
        penalty_months = 3 if bond.held_months < 60 else 0
        self.config.emergency_fund.hy_account_balance = round(self.config.emergency_fund.hy_account_balance + redemption_value, 2)
        bond.status = "redeemed"
        self._recompute_emergency_fund()
        ef = self.config.emergency_fund
        return {
            "bond_id": bond.bond_id,
            "redemption_value": redemption_value,
            "penalty_months": penalty_months,
            "status": bond.status,
            "emergency_fund_check": {
                "target_amount": ef.target_amount,
                "hy_account_balance_after": ef.hy_account_balance,
                "available_surplus_after": ef.available_surplus,
            },
        }

    # ------------------------------------------------------------ time & summary tools

    @tool
    def simulate_month(self, months: int = 1) -> dict:
        """Advance the environment clock, accrue CD interest, and advance I Bond time.

        Args:
            months: Number of months to advance, default 1.

        Returns:
            The new clock date, CD events, I Bond events, and threshold flags.
        """
        try:
            n = int(months)
        except (TypeError, ValueError):
            return self._refuse("INVALID_MONTHS", "months must be a positive integer")
        if n < 1:
            return self._refuse("INVALID_MONTHS", "months must be >= 1")
        prev_clock = _parse_date(self.config.current_time)
        new_clock = _add_months(prev_clock, n)
        self.config.current_time = _fmt(new_clock)
        cd_events: List[dict] = []
        ibond_events: List[dict] = []
        flags: List[str] = []

        for rung in self.config.cd_ladder:
            if rung.status == "closed_early":
                continue
            if rung.status == "planned":
                rung.status = "open"
                cd_events.append({"rung_id": rung.rung_id, "event": "opened"})
            if rung.status == "open":
                if _parse_date(rung.maturity_date) <= new_clock:
                    rung.status = "matured"
                    cd_events.append({"rung_id": rung.rung_id, "event": "matured"})
            if rung.status == "matured":
                if not rung.transferred_to_hysa and _parse_date(rung.maturity_date) <= prev_clock:
                    rate = self._find_cd_rate(rung.institution, rung.term_months)
                    if rate is not None:
                        old_maturity = rung.maturity_date
                        new_principal = self._cd_maturity_value_for(rung)
                        rung.principal = new_principal
                        rung.issue_date = old_maturity
                        rung.maturity_date = _fmt(_add_months(_parse_date(old_maturity), rung.term_months))
                        rung.apy = rate.apy
                        rung.projected_interest = self._cd_projected_interest(rung.principal, rung.apy, rung.term_months)
                        rung.penalty_months = self._penalty_for(rung.institution, rung.term_months) or 0
                        rung.status = "open"
                        rung.transferred_to_hysa = False
                        cd_events.append({"rung_id": rung.rung_id, "event": "auto_renewed"})
                    else:
                        flags.append(f"rung {rung.rung_id}: auto-renewal rate not available; left matured")

        for bond in self.config.ibond_holdings:
            if bond.status != "held":
                continue
            any_reset = False
            for _step in range(n):
                if bond.status != "held":
                    break
                cur_prev = bond.held_months
                bond.held_months += 1
                rate_reset = (bond.held_months % 6 == 0)
                if rate_reset:
                    any_reset = True
                    new_period = bond.held_months // 6
                    new_semi = self._ibond_semi_rate(bond, new_period)
                    if abs(new_semi - bond.semi_annual_inflation_rate) > 1e-12:
                        bond.semi_annual_inflation_rate = new_semi
                        flags.append(f"bond {bond.bond_id}: semiannual inflation reset to {new_semi:.4f}")
                    else:
                        flags.append(f"bond {bond.bond_id}: semiannual inflation held at {new_semi:.4f} (no newer announcement)")
                bond.composite_rate = round(self._composite(bond.fixed_rate, bond.semi_annual_inflation_rate), 4)
                bond.current_value = self._ibond_redemption_value(bond, bond.held_months)
                if cur_prev < 12 <= bond.held_months:
                    flags.append(f"bond {bond.bond_id} is now redeemable (held 12 months)")
                if cur_prev < 60 <= bond.held_months:
                    flags.append(f"bond {bond.bond_id} reached 5-year threshold; no early redemption penalty")
                if bond.held_months >= 360:
                    bond.status = "matured"
                    flags.append(f"bond {bond.bond_id} reached 30-year maturity")
            ibond_events.append({"bond_id": bond.bond_id, "held_months": bond.held_months, "rate_reset": any_reset})

        self._recompute_emergency_fund()
        return {"clock": self.config.current_time, "cd_events": cd_events, "ibond_events": ibond_events, "flags": flags}

    @tool
    def get_plan_summary(self) -> dict:
        """Produce the final consolidated plan deliverable.

        Returns:
            The PlanSummary with budget, emergency fund, CD ladder, I Bonds, and total assets.
        """
        self._recompute_emergency_fund()
        income = self._monthly_income()
        expenses = self._monthly_expenses()
        surplus = round(income - expenses, 2)
        needs = self._monthly_needs()
        buckets, _ = self._bucket_summary()
        ef = self.config.emergency_fund

        ladder_principal = 0.0
        ladder_interest = 0.0
        schedule: List[dict] = []
        cd_balance_total = 0.0
        for rung in self.config.cd_ladder:
            cd_balance_total = round(cd_balance_total + self._cd_current_balance(rung), 2)
            if rung.status == "closed_early":
                continue
            if rung.status == "matured" and rung.transferred_to_hysa:
                continue
            ladder_principal = round(ladder_principal + self._cd_committed_principal(rung), 2)
            ladder_interest = round(ladder_interest + rung.projected_interest, 2)
            schedule.append({
                "rung_id": rung.rung_id,
                "maturity_date": rung.maturity_date,
                "principal": rung.principal,
                "projected_interest": rung.projected_interest,
            })

        ibond_principal = 0.0
        ibond_current = 0.0
        ibond_redemption = 0.0
        for bond in self.config.ibond_holdings:
            if bond.status == "redeemed":
                continue
            value = self._ibond_redemption_value(bond, bond.held_months)
            bond.current_value = value
            ibond_principal = round(ibond_principal + bond.purchase_amount, 2)
            ibond_current = round(ibond_current + value, 2)
            ibond_redemption = round(ibond_redemption + value, 2)

        total_assets = round(ef.hy_account_balance + cd_balance_total + ibond_current, 2)
        summary = PlanSummary(
            as_of=self.config.rate_snapshot.as_of_date,
            monthly_income=income,
            monthly_expenses=expenses,
            surplus=surplus,
            monthly_essential_expenses=needs,
            buckets={k: BucketSummary(**v) for k, v in buckets.items()},
            emergency_fund=EmergencyFundSummary(
                target_amount=ef.target_amount,
                hy_account_balance=ef.hy_account_balance,
                months_covered=ef.months_covered,
                available_surplus=ef.available_surplus,
                readiness=ef.months_covered >= ef.goal_months,
            ),
            cd_ladder=CdLadderSummary(
                principal=ladder_principal,
                projected_interest=ladder_interest,
                maturity_schedule=[MaturityScheduleRow(**r) for r in schedule],
            ),
            ibonds=IBondsSummary(
                principal=ibond_principal,
                current_value=ibond_current,
                redemption_value=ibond_redemption,
            ),
            total_low_risk_assets=total_assets,
        )
        return summary.model_dump()


TOOL_CLASS = HouseholdSavingsPlanner
