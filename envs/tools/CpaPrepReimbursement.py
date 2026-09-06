"""CPA prep purchase and firm reimbursement environment.

Reproduces the candidate journey: compare Becker/UWorld CPA review packages,
buy and activate a FAR prep course, then submit the purchase amount through an
Expensify-style policy, report, approval, and reimbursement workflow.
"""
import calendar
import json
import re
from datetime import datetime, timedelta
from typing import Dict, List, Optional

from pydantic import BaseModel, Field

from src.utils.decorator import tool


# ---------------------------------------------------------------------------
# Database schema
# ---------------------------------------------------------------------------

class Vendor(BaseModel):
    """A CPA review provider whose catalog, trial, guarantee and financing rules apply."""
    vendor_id: str = Field(..., description="Provider key, either becker or uworld.")
    name: str = Field(..., description="Display name, e.g. Becker CPA Review.")
    website: str = Field(..., description="Vendor website URL.")
    free_trial_days: int = Field(..., ge=0, description="Length of the vendor's free trial in days.")
    pass_guarantee_text: str = Field(..., description="Vendor pass-guarantee offer as shown on the course page.")
    financing_options: List[str] = Field(default_factory=list, description="Financing plans offered by the vendor.")


class Product(BaseModel):
    """A purchasable CPA review package with price, access, and feature data."""
    product_id: str = Field(..., description="Environment product key, e.g. becker-pro or uworld-far-plus.")
    vendor_id: str = Field(..., description="Owning vendor id.")
    name: str = Field(..., description="Package name, e.g. Pro, FAR+, Elite-Unlimited.")
    package_type: str = Field(..., pattern="^(full|single_section)$", description="full or single_section.")
    exam_sections: List[str] = Field(default_factory=list, description="Exam sections covered, e.g. AUD,FAR,REG or FAR.")
    access_months: str = Field(..., description="Access window: 6, 18, 24, 36, or unlimited for StudyPass.")
    list_price_cents: int = Field(..., ge=1, description="Catalog list price in cents.")
    sale_price_cents: Optional[int] = Field(default=None, ge=0, description="Current sale price in cents, or null.")
    discount_code: Optional[str] = Field(default=None, description="Optional vendor discount code, e.g. ELITE2299.")
    textbooks: str = Field(default="print_ebook", pattern="^(print_ebook|ebook_only|none)$", description="print_ebook, ebook_only, or none.")
    features: List[str] = Field(default_factory=list, description="Feature flags such as video_lectures, mcq_bank.")
    pass_guarantee: bool = Field(default=False, description="Whether the package carries a monetary pass guarantee.")
    included_bonuses: List[str] = Field(default_factory=list, description="Bonus items bundled with the package.")


class Customer(BaseModel):
    """The candidate and firm employee whose identity spans purchase and reimbursement."""
    customer_id: str = Field(..., description="Customer key, e.g. CUST-fernando.")
    first_name: str = Field(default="", description="Customer first name.")
    last_name: str = Field(default="", description="Customer last name.")
    email: str = Field(..., description="Email used as the Expensify employeeEmail.")
    firm_name: str = Field(default="", description="The employer whose policy reimburses.")
    employee_id: Optional[str] = Field(default=None, description="Expensify EmployeeUserId.")
    submits_to_email: Optional[str] = Field(default=None, description="Manager/approver email.")


class VendorAccount(BaseModel):
    """An account at a vendor used to activate course access."""
    account_id: str = Field(..., description="Vendor account id returned by create_vendor_account.")
    vendor_id: str = Field(..., description="Vendor this account belongs to.")
    customer_id: str = Field(..., description="Owner customer id.")
    email: str = Field(..., description="Login email, unique per vendor.")
    created_at: str = Field(..., description="ISO-8601 timestamp when the account was created.")


class Order(BaseModel):
    """A single package purchase and the source amount for the reimbursement expense."""
    order_id: str = Field(..., description="Order key, e.g. ORD-1042.")
    customer_id: str = Field(..., description="Buying customer id.")
    product_id: str = Field(..., description="Purchased product id.")
    vendor_id: str = Field(..., description="Vendor of the purchased product.")
    list_price_cents: int = Field(..., ge=1, description="Product list price copied onto the order.")
    discount_cents: int = Field(default=0, ge=0, description="Discount from sale price or discount code.")
    processing_fee_cents: int = Field(default=0, ge=0, description="Financing processing fee, nonzero only for Becker Flex Pay.")
    total_cents: int = Field(default=0, ge=0, description="Computed list_price - discount + processing_fee.")
    payment_method: str = Field(default="card", pattern="^(card|flex_pay|affirm)$", description="card, flex_pay, or affirm.")
    financing_plan: Optional[str] = Field(default=None, description="Financing plan such as 6-month, 12-month, or 24-month.")
    discount_code_used: Optional[str] = Field(default=None, description="Discount code applied at creation, if any.")
    cancellation_reason: Optional[str] = Field(default=None, description="Optional reason recorded on cancel/refund.")
    status: str = Field(default="created", pattern="^(created|paid|cancelled|refunded)$", description="Order lifecycle status.")
    created_at: str = Field(..., description="ISO-8601 order creation timestamp.")
    paid_at: Optional[str] = Field(default=None, description="ISO-8601 payment timestamp, set by pay_order.")


class Entitlement(BaseModel):
    """Activated course access for the FAR section and its access window."""
    entitlement_id: str = Field(..., description="Entitlement key, e.g. ENT-778.")
    order_id: str = Field(..., description="Order that produced the entitlement.")
    vendor_account_id: str = Field(..., description="Vendor account used for activation.")
    section: str = Field(..., description="Exam section, FAR in this environment.")
    status: str = Field(default="pending", pattern="^(pending|active|expired|extension_requested)$", description="Entitlement status.")
    access_start: str = Field(..., description="ISO-8601 purchase date; access begins at purchase, not activation.")
    access_end: str = Field(..., description="ISO-8601 access expiry derived from the product access window or extension.")
    activated_at: str = Field(..., description="ISO-8601 activation timestamp.")
    extension_exam_date: Optional[str] = Field(default=None, description="Exam registration date recorded on extension.")


class PolicyCategory(BaseModel):
    """A firm expense policy category."""
    name: str = Field(..., description="Category name, e.g. Professional Development.")
    enabled: bool = Field(default=True, description="Whether the category can be used.")
    maxExpenseAmount: Optional[int] = Field(default=None, ge=0, description="Optional per-expense cap in cents.")
    areCommentsRequired: bool = Field(default=False, description="Whether a comment is required on this category.")
    glCode: str = Field(default="", description="General ledger code.")


class PolicyTag(BaseModel):
    """A firm expense policy tag."""
    name: str = Field(..., description="Tag name, e.g. CPA Program.")
    glCode: str = Field(default="", description="General ledger code.")
    enabled: bool = Field(default=True, description="Whether the tag can be used.")


class PolicyEmployee(BaseModel):
    """A member of the firm's expense policy."""
    email: str = Field(..., description="Employee email.")
    role: str = Field(default="user", description="user or admin.")
    submitsTo: Optional[str] = Field(default=None, description="Manager email for approval routing.")


class PolicyTaxRate(BaseModel):
    """A tax rate option on the policy."""
    rate: float = Field(default=0.0, ge=0, description="Tax rate as a percentage.")
    name: str = Field(..., description="Rate display name.")
    rateID: str = Field(..., description="Expensify rate id.")


class PolicyTax(BaseModel):
    """Tax configuration for the policy."""
    default: str = Field(default="id_TAX_OPTION_0", description="Default tax rateID.")
    rates: List[PolicyTaxRate] = Field(default_factory=list, description="Available tax rates.")


class Policy(BaseModel):
    """The firm's expense reimbursement policy."""
    policy_id: str = Field(..., description="Expensify policy id, e.g. 0123456789ABCDEF.")
    name: str = Field(..., description="Policy display name.")
    output_currency: str = Field(default="USD", description="ISO 4217 currency code.")
    plan: str = Field(default="corporate", pattern="^(team|corporate)$", description="team or corporate.")
    owner: str = Field(..., description="Policy owner email.")
    categories: List[PolicyCategory] = Field(default_factory=list, description="Categories with policy constraints.")
    tags: List[PolicyTag] = Field(default_factory=list, description="Valid tags.")
    employees: List[PolicyEmployee] = Field(default_factory=list, description="Policy members with approval routing.")
    tax: PolicyTax = Field(default_factory=PolicyTax, description="Tax rates and default rateID.")


class Expense(BaseModel):
    """One reimbursable expense transaction, amounts in cents."""
    transaction_id: str = Field(..., description="Expensify transactionID returned by create_expense.")
    employee_email: str = Field(..., description="Employee who owns the expense.")
    merchant: str = Field(..., description="Merchant name, e.g. Becker CPA Review.")
    amount: int = Field(..., ge=1, description="Expense amount in cents.")
    currency: str = Field(default="USD", description="ISO 4217 currency code.")
    date: str = Field(..., description="Expense date in yyyy-mm-dd format.")
    category: Optional[str] = Field(default=None, description="Policy category name; must be enabled when provided.")
    tag: Optional[str] = Field(default=None, description="Policy tag name, or null.")
    comment: Optional[str] = Field(default=None, description="Optional comment, required when category requires comments.")
    reimbursable: bool = Field(default=True, description="Whether the expense is reimbursable.")
    billable: bool = Field(default=False, description="Whether the expense is billable.")
    report_id: Optional[str] = Field(default=None, description="Report this expense is attached to, or null.")
    policy_id: str = Field(..., description="Policy that validates the expense.")
    external_id: Optional[str] = Field(default=None, description="Optional unique custom external identifier.")


class Report(BaseModel):
    """An expense report advancing through OPEN, SUBMITTED, APPROVED, and REIMBURSED."""
    report_id: str = Field(..., description="Report key with R prefix, e.g. R006AseGxMka.")
    title: str = Field(..., description="Report title supplied at creation.")
    policy_id: str = Field(..., description="Owning policy id.")
    employee_email: str = Field(..., description="Report owner's employee email.")
    status: str = Field(default="OPEN", pattern="^(OPEN|SUBMITTED|APPROVED|REIMBURSED|ARCHIVED)$", description="Report state machine status.")
    total_cents: int = Field(default=0, ge=0, description="Computed sum of attached expense amounts.")
    fields: Dict[str, str] = Field(default_factory=dict, description="Optional custom report fields.")
    created_at: str = Field(..., description="ISO-8601 report creation timestamp.")


# ---------------------------------------------------------------------------
# Seed data
# ---------------------------------------------------------------------------

def _seed_vendors() -> Dict[str, Vendor]:
    return {
        "becker": Vendor(
            vendor_id="becker",
            name="Becker CPA Review",
            website="https://www.becker.com",
            free_trial_days=14,
            pass_guarantee_text="Pro/Pro+ $1,000 Pass Guarantee ($250 per exam part)",
            financing_options=["Flex Pay 6-month", "Flex Pay 12-month", "Flex Pay 24-month"],
        ),
        "uworld": Vendor(
            vendor_id="uworld",
            name="UWorld Roger CPA Review",
            website="https://accounting.uworld.com",
            free_trial_days=7,
            pass_guarantee_text="Elite-Unlimited+ up to $1,000 back ($250 per section)",
            financing_options=["Affirm"],
        ),
    }


def _seed_products() -> Dict[str, Product]:
    becker_full = ["video_lectures", "mcq_bank", "task_based_simulations", "ai_assistant",
                   "adaptive_practice", "study_planner", "flashcards", "mobile_app",
                   "mock_exams", "live_classes", "tutoring", "cpe_subscription"]
    uworld_full = ["video_lectures", "mcq_bank", "task_based_simulations", "ai_assistant",
                   "study_planner", "flashcards", "mobile_app", "mock_exams"]
    return {
        "becker-pro": Product(
            product_id="becker-pro", vendor_id="becker", name="Pro", package_type="full",
            exam_sections=["AUD", "FAR", "REG"], access_months="unlimited",
            list_price_cents=384500, sale_price_cents=249900, textbooks="print_ebook",
            features=becker_full, pass_guarantee=True,
            included_bonuses=["1-Year CPE Subscription ($799 value)", "Final Review ($599 value)",
                              "ExamSolver ($299 value)", "5 Success Coaching + 5 one-on-one tutoring"],
        ),
        "becker-pro-plus": Product(
            product_id="becker-pro-plus", vendor_id="becker", name="Pro+", package_type="full",
            exam_sections=["AUD", "FAR", "REG"], access_months="unlimited",
            list_price_cents=404400, sale_price_cents=269800, textbooks="print_ebook",
            features=becker_full, pass_guarantee=True,
            included_bonuses=["1-Year CPE Subscription ($799 value)", "Final Review ($599 value)",
                              "ExamSolver ($299 value)", "5 Success Coaching + 5 one-on-one tutoring"],
        ),
        "becker-concierge": Product(
            product_id="becker-concierge", vendor_id="becker", name="Concierge", package_type="full",
            exam_sections=["AUD", "FAR", "REG", "BAR", "ISC", "TCP"], access_months="unlimited",
            list_price_cents=634900, sale_price_cents=499900, textbooks="print_ebook",
            features=becker_full, pass_guarantee=True,
            included_bonuses=["1-Year CPE Subscription ($799 value)", "Final Review ($599 value)",
                              "ExamSolver ($299 value)", "Unlimited Success Coaching + tutoring"],
        ),
        "becker-advantage": Product(
            product_id="becker-advantage", vendor_id="becker", name="Advantage", package_type="full",
            exam_sections=["AUD", "FAR", "REG"], access_months="24",
            list_price_cents=249900, sale_price_cents=249900, textbooks="print_ebook",
            features=["video_lectures", "mcq_bank", "task_based_simulations", "study_planner",
                      "flashcards", "mobile_app", "mock_exams"],
            pass_guarantee=False,
            included_bonuses=["Final Review ($599 value)", "ExamSolver ($299 value)"],
        ),
        "becker-far-single": Product(
            product_id="becker-far-single", vendor_id="becker", name="Financial (FAR) Exam Review",
            package_type="single_section", exam_sections=["FAR"], access_months="24",
            list_price_cents=84900, sale_price_cents=84900, textbooks="print_ebook",
            features=["video_lectures", "mcq_bank", "task_based_simulations", "study_planner",
                      "flashcards", "mobile_app"],
            pass_guarantee=False, included_bonuses=[],
        ),
        "uworld-elite-plus": Product(
            product_id="uworld-elite-plus", vendor_id="uworld", name="Elite-Unlimited+", package_type="full",
            exam_sections=["AUD", "FAR", "REG", "BAR", "ISC", "TCP"], access_months="unlimited",
            list_price_cents=389900, sale_price_cents=229900, discount_code="ELITE2299",
            textbooks="print_ebook",
            features=uworld_full + ["live_classes", "cpe_subscription"], pass_guarantee=True,
            included_bonuses=["1-Year Surgent CPE", "2 full mock exams per core section"],
        ),
        "uworld-elite": Product(
            product_id="uworld-elite", vendor_id="uworld", name="Elite-Unlimited", package_type="full",
            exam_sections=["AUD", "FAR", "REG", "BAR"], access_months="unlimited",
            list_price_cents=389900, sale_price_cents=229900, discount_code="ELITE2299",
            textbooks="print_ebook", features=uworld_full, pass_guarantee=False,
            included_bonuses=["2 full mock exams per core section"],
        ),
        "uworld-premier": Product(
            product_id="uworld-premier", vendor_id="uworld", name="Premier", package_type="full",
            exam_sections=["AUD", "FAR", "REG", "BAR"], access_months="18",
            list_price_cents=349900, sale_price_cents=199900, textbooks="ebook_only",
            features=uworld_full, pass_guarantee=False,
            included_bonuses=["1 full mock exam per core section"],
        ),
        "uworld-far-plus": Product(
            product_id="uworld-far-plus", vendor_id="uworld", name="FAR+", package_type="single_section",
            exam_sections=["FAR"], access_months="unlimited",
            list_price_cents=99900, sale_price_cents=79900, textbooks="print_ebook",
            features=["video_lectures", "mcq_bank", "task_based_simulations", "ai_assistant",
                      "study_planner", "mock_exams", "flashcards", "mobile_app", "live_classes"],
            pass_guarantee=False,
            included_bonuses=["2 full FAR mock exams", "FAR Boot Camps"],
        ),
        "uworld-far": Product(
            product_id="uworld-far", vendor_id="uworld", name="FAR", package_type="single_section",
            exam_sections=["FAR"], access_months="6",
            list_price_cents=89900, sale_price_cents=69900, textbooks="ebook_only",
            features=["video_lectures", "mcq_bank", "task_based_simulations", "ai_assistant",
                      "study_planner", "mock_exams", "flashcards", "mobile_app"],
            pass_guarantee=False, included_bonuses=[],
        ),
    }


def _seed_customers() -> Dict[str, Customer]:
    return {
        "CUST-fernando": Customer(
            customer_id="CUST-fernando", first_name="Fernando", last_name="Ortiz",
            email="fernando.ortiz@meridian-cpa.com", firm_name="Meridian & Co LLP",
            employee_id="E-1042", submits_to_email="maria.lopez@meridian-cpa.com",
        ),
    }


def _seed_policies() -> Dict[str, Policy]:
    return {
        "0123456789ABCDEF": Policy(
            policy_id="0123456789ABCDEF",
            name="Meridian & Co LLP Policy",
            output_currency="USD",
            plan="corporate",
            owner="admin@meridian-cpa.com",
            categories=[
                PolicyCategory(name="Professional Development", enabled=True, maxExpenseAmount=500000,
                               areCommentsRequired=True, glCode=""),
                PolicyCategory(name="Exam & Licensing Fees", enabled=True, maxExpenseAmount=250000,
                               areCommentsRequired=False, glCode=""),
                PolicyCategory(name="Transportation", enabled=True, maxExpenseAmount=250000,
                               areCommentsRequired=False, glCode=""),
                PolicyCategory(name="Meals", enabled=True, maxExpenseAmount=100000,
                               areCommentsRequired=True, glCode=""),
                PolicyCategory(name="Lodging", enabled=True, maxExpenseAmount=400000,
                               areCommentsRequired=False, glCode=""),
                PolicyCategory(name="Technology", enabled=True, maxExpenseAmount=200000,
                               areCommentsRequired=False, glCode=""),
                PolicyCategory(name="Office Supplies", enabled=True, maxExpenseAmount=100000,
                               areCommentsRequired=False, glCode=""),
                PolicyCategory(name="Other", enabled=False, maxExpenseAmount=None,
                               areCommentsRequired=False, glCode=""),
            ],
            tags=[
                PolicyTag(name="CPA Program", glCode="", enabled=True),
                PolicyTag(name="Client:Acme", glCode="", enabled=True),
                PolicyTag(name="Client:Globex", glCode="", enabled=True),
            ],
            employees=[
                PolicyEmployee(email="fernando.ortiz@meridian-cpa.com", role="user",
                               submitsTo="maria.lopez@meridian-cpa.com"),
                PolicyEmployee(email="maria.lopez@meridian-cpa.com", role="admin"),
                PolicyEmployee(email="admin@meridian-cpa.com", role="admin"),
            ],
            tax=PolicyTax(default="id_TAX_OPTION_0", rates=[
                PolicyTaxRate(rate=0.0, name="Standard 0%", rateID="id_TAX_OPTION_0"),
            ]),
        ),
    }


class CpaPrepScenario(BaseModel):
    """Top-level scenario model holding the complete environment state."""
    current_time: str = Field(default="2026-03-02T14:00:00Z", description="Current time as an ISO-8601 string.")
    order_counter: int = Field(default=1042, ge=0, description="Counter used to derive deterministic order ids.")
    account_counter: int = Field(default=221, ge=0, description="Counter used to derive deterministic vendor account ids.")
    entitlement_counter: int = Field(default=778, ge=0, description="Counter used to derive deterministic entitlement ids.")
    transaction_counter: int = Field(default=6720309558248016, ge=0, description="Counter used to derive transaction ids.")
    report_counter: int = Field(default=0, ge=0, description="Counter used to derive report ids.")
    file_counter: int = Field(default=5429137734434770049, ge=0, description="Counter used to derive export filenames.")
    vendors: Dict[str, Vendor] = Field(default_factory=_seed_vendors, description="Vendors by vendor_id.")
    products: Dict[str, Product] = Field(default_factory=_seed_products, description="Products by product_id.")
    customers: Dict[str, Customer] = Field(default_factory=_seed_customers, description="Customers by customer_id.")
    vendor_accounts: Dict[str, VendorAccount] = Field(default_factory=dict, description="Vendor accounts by account_id.")
    orders: Dict[str, Order] = Field(default_factory=dict, description="Orders by order_id.")
    entitlements: Dict[str, Entitlement] = Field(default_factory=dict, description="Entitlements by entitlement_id.")
    policies: Dict[str, Policy] = Field(default_factory=_seed_policies, description="Firm policies by policy_id.")
    expenses: Dict[str, Expense] = Field(default_factory=dict, description="Expenses by transaction_id.")
    reports: Dict[str, Report] = Field(default_factory=dict, description="Reports by report_id.")
    exported_files: Dict[str, str] = Field(default_factory=dict, description="Export filename to file content.")


DATABASE_SCHEMA = [
    Vendor, Product, Customer, VendorAccount, Order, Entitlement,
    PolicyCategory, PolicyTag, PolicyEmployee, PolicyTaxRate, PolicyTax,
    Policy, Expense, Report, CpaPrepScenario,
]


# ---------------------------------------------------------------------------
# Environment class
# ---------------------------------------------------------------------------

class CpaPrepReimbursement:
    """CPA prep purchase and firm reimbursement environment."""

    _WEB_STATUS = {
        "OPEN": "Open",
        "SUBMITTED": "Processing",
        "APPROVED": "Approved",
        "REIMBURSED": "Reimbursed",
        "ARCHIVED": "Closed",
    }

    def __init__(self, config: dict):
        """Initialize the environment; ALL state lives in self.config."""
        self.config = CpaPrepScenario(**config)

    # ----- private helpers -------------------------------------------------

    def _parse_ts(self, ts: str) -> datetime:
        return datetime.fromisoformat(ts.replace("Z", "+00:00"))

    def _fmt_ts(self, dt: datetime) -> str:
        return dt.strftime("%Y-%m-%dT%H:%M:%SZ")

    def _now_ts(self) -> str:
        return self.config.current_time

    def _advance_time(self, minutes: int = 1) -> str:
        dt = self._parse_ts(self.config.current_time) + timedelta(minutes=minutes)
        self.config.current_time = self._fmt_ts(dt)
        return self.config.current_time

    def _add_months(self, dt: datetime, months: int) -> datetime:
        month_index = dt.year * 12 + (dt.month - 1) + months
        year = month_index // 12
        month = month_index % 12 + 1
        day = min(dt.day, calendar.monthrange(year, month)[1])
        return dt.replace(year=year, month=month, day=day)

    def _base36(self, n: int) -> str:
        chars = "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ"
        if n == 0:
            return "0"
        out = ""
        while n > 0:
            n, r = divmod(n, 36)
            out = chars[r] + out
        return out

    def _next_id(self, prefix: str, counter_field: str) -> str:
        counter = getattr(self.config, counter_field)
        setattr(self.config, counter_field, counter + 1)
        return f"{prefix}-{counter}"

    def _fmt_cents(self, cents: int) -> str:
        dollars = cents // 100
        remainder = cents % 100
        if remainder == 0:
            return f"${dollars:,}"
        return f"${dollars:,}.{remainder:02d}"

    def _access_label(self, product: Product) -> str:
        m = product.access_months
        if m == "unlimited":
            if product.vendor_id == "uworld":
                return "3-yr StudyPass"
            return "Unlimited (36-mo horizon)"
        return f"{m} months"

    def _textbook_label(self, product: Product) -> str:
        t = product.textbooks
        if t == "none":
            return "None"
        if t == "ebook_only":
            return "eBook only"
        if product.vendor_id == "becker":
            return "Print + digital"
        return "Print + eBook"

    def _mcq_label(self, product: Product) -> str:
        if product.package_type == "single_section" and product.vendor_id == "becker":
            return "FAR library"
        if product.vendor_id == "becker":
            return "9,500+"
        return "9,000+ (all sections)"

    def _pass_guarantee_label(self, product: Product) -> str:
        if not product.pass_guarantee:
            return "None"
        if product.product_id in ("becker-pro", "becker-pro-plus"):
            return "$1,000 ($250/part)"
        if product.product_id == "becker-concierge":
            return "100% money-back"
        if product.product_id == "uworld-elite-plus":
            return "$1,000 ($250/section)"
        return "$1,000"

    def _product_list_item(self, product: Product) -> dict:
        return {
            "product_id": product.product_id,
            "vendor_id": product.vendor_id,
            "name": product.name,
            "package_type": product.package_type,
            "exam_sections": list(product.exam_sections),
            "access_months": product.access_months,
            "textbooks": product.textbooks,
            "list_price_cents": product.list_price_cents,
            "sale_price_cents": product.sale_price_cents,
            "features": list(product.features),
        }

    def _valid_date(self, s) -> bool:
        if not isinstance(s, str):
            return False
        if not re.match(r"^\d{4}-\d{2}-\d{2}$", s):
            return False
        try:
            datetime.strptime(s, "%Y-%m-%d")
            return True
        except ValueError:
            return False

    def _policy_member(self, policy: Policy, email: str) -> bool:
        if not isinstance(email, str):
            return False
        return any(e.email.lower() == email.lower() for e in policy.employees)

    def _find_category(self, policy: Policy, name: str) -> Optional[PolicyCategory]:
        if not isinstance(name, str):
            return None
        for c in policy.categories:
            if c.name.lower() == name.lower():
                return c
        return None

    def _find_tag(self, policy: Policy, name: str) -> Optional[PolicyTag]:
        if not isinstance(name, str):
            return None
        for t in policy.tags:
            if t.name.lower() == name.lower():
                return t
        return None

    def _find_employee(self, policy: Policy, email: str) -> Optional[PolicyEmployee]:
        if not isinstance(email, str):
            return None
        for e in policy.employees:
            if e.email.lower() == email.lower():
                return e
        return None

    def _recompute_report_total(self, report_id: str) -> None:
        report = self.config.reports[report_id]
        total = sum(e.amount for e in self.config.expenses.values() if e.report_id == report_id)
        report.total_cents = total

    def _attached_expenses(self, report_id: str) -> List[Expense]:
        return sorted(
            [e for e in self.config.expenses.values() if e.report_id == report_id],
            key=lambda e: e.transaction_id,
        )

    def _build_export_content(self, reports: List[Report], file_extension: str) -> str:
        if file_extension == "json":
            data = []
            for report in reports:
                data.append({
                    "reportID": report.report_id,
                    "title": report.title,
                    "status": report.status,
                    "total_cents": report.total_cents,
                    "employee_email": report.employee_email,
                    "expenses": [
                        {"transactionID": e.transaction_id, "merchant": e.merchant, "amount": e.amount,
                         "category": e.category, "date": e.date}
                        for e in self._attached_expenses(report.report_id)
                    ],
                })
            return json.dumps(data, indent=2)
        if file_extension == "xml":
            parts = ['<?xml version="1.0" encoding="UTF-8"?>', "<reports>"]
            for report in reports:
                parts.append(f'  <report id="{report.report_id}" status="{report.status}" total_cents="{report.total_cents}">')
                parts.append(f"    <title>{report.title}</title>")
                for e in self._attached_expenses(report.report_id):
                    parts.append(f'    <expense merchant="{e.merchant}" amount="{e.amount}" category="{e.category or ""}" />')
                parts.append("  </report>")
            parts.append("</reports>")
            return "\n".join(parts) + "\n"
        # csv and xlsx share the tabular content
        lines = ["Merchant,Original Amount,Category,Report number,Expense number"]
        for report in reports:
            for e in self._attached_expenses(report.report_id):
                merchant = e.merchant
                if "," in merchant or '"' in merchant:
                    merchant = '"' + merchant.replace('"', '""') + '"'
                category = e.category or ""
                if "," in category or '"' in category:
                    category = '"' + category.replace('"', '""') + '"'
                lines.append(f"{merchant},{e.amount},{category},{report.report_id},{e.transaction_id}")
        return "\n".join(lines) + "\n"

    # ----- catalog tools ---------------------------------------------------

    @tool
    def list_vendors(self) -> dict:
        """Discover available CPA review vendors and their trial, guarantee, and financing policies.

        Args:
            None.

        Returns:
            Dictionary with a vendors list keyed by vendor metadata.
        """
        vendors = [self.config.vendors[vid].model_dump() for vid in sorted(self.config.vendors.keys())]
        return {"vendors": vendors}

    @tool
    def list_products(self, vendor_id: Optional[str] = None, section: Optional[str] = None,
                      package_type: Optional[str] = None) -> dict:
        """List CPA review packages with optional vendor, section, and package-type filters.

        Args:
            vendor_id: Optional filter by vendor_id, e.g. becker or uworld.
            section: Optional filter for products covering this exam section, e.g. FAR.
            package_type: Optional filter by full or single_section.

        Returns:
            Dictionary with a products list matching the supplied filters, or a refusal.
        """
        if vendor_id is not None and vendor_id not in self.config.vendors:
            return {"responseCode": 404, "responseMessage": "VENDOR_NOT_FOUND"}
        if package_type is not None and package_type not in ("full", "single_section"):
            return {"responseCode": 400, "responseMessage": "INVALID_PACKAGE_TYPE"}
        if section is not None and not isinstance(section, str):
            return {"responseCode": 400, "responseMessage": "INVALID_SECTION"}
        result = []
        for pid in sorted(self.config.products.keys()):
            product = self.config.products[pid]
            if vendor_id is not None and product.vendor_id != vendor_id:
                continue
            if section is not None and section not in product.exam_sections:
                continue
            if package_type is not None and product.package_type != package_type:
                continue
            result.append(self._product_list_item(product))
        return {"products": result}

    @tool
    def get_product(self, product_id: str) -> dict:
        """Return full product detail, including pass guarantee, discount code, and bonuses.

        Args:
            product_id: Product to inspect, e.g. uworld-far-plus.

        Returns:
            Dictionary with the full product object, or PRODUCT_NOT_FOUND.
        """
        if product_id not in self.config.products:
            return {"responseCode": 404, "responseMessage": "PRODUCT_NOT_FOUND"}
        return {"product": self.config.products[product_id].model_dump()}

    @tool
    def compare_products(self, product_ids: list) -> dict:
        """Show a side-by-side comparison of 2-4 products.

        Args:
            product_ids: 2-4 distinct product_ids to compare.

        Returns:
            Dictionary with a comparison matrix, or a refusal.
        """
        if not isinstance(product_ids, list):
            return {"responseCode": 400, "responseMessage": "INVALID_PRODUCT_IDS"}
        if len(product_ids) > 4:
            return {"responseCode": 400, "responseMessage": "TOO_MANY_PRODUCTS"}
        if len(product_ids) < 2:
            return {"responseCode": 404, "responseMessage": "PRODUCT_NOT_FOUND"}
        products = []
        seen = []
        for pid in product_ids:
            if not isinstance(pid, str) or pid not in self.config.products:
                return {"responseCode": 404, "responseMessage": "PRODUCT_NOT_FOUND"}
            if pid in seen:
                return {"responseCode": 400, "responseMessage": "DUPLICATE_PRODUCT"}
            seen.append(pid)
            products.append(self.config.products[pid])

        rows = []

        def add_row(attribute: str, value_fn):
            row = {"attribute": attribute}
            for pid, product in zip(product_ids, products):
                row[pid] = value_fn(product)
            rows.append(row)

        add_row("Price (sale)", lambda p: self._fmt_cents(p.sale_price_cents if p.sale_price_cents is not None else p.list_price_cents))
        add_row("Price (list)", lambda p: self._fmt_cents(p.list_price_cents))
        add_row("Discount", lambda p: self._fmt_cents(p.list_price_cents - p.sale_price_cents) if p.sale_price_cents is not None else "None")
        add_row("Access", self._access_label)
        add_row("Textbooks", self._textbook_label)
        add_row("MCQs", self._mcq_label)
        add_row("Pass guarantee", self._pass_guarantee_label)
        add_row("Features", lambda p: ", ".join(p.features))
        add_row("Bonuses", lambda p: "; ".join(p.included_bonuses) if p.included_bonuses else "None")
        return {"comparison": rows}

    # ----- purchase tools --------------------------------------------------

    @tool
    def create_order(self, customer_id: str, product_id: str, discount_code: Optional[str] = None,
                     payment_method: str = "card", financing_plan: Optional[str] = None) -> dict:
        """Create a pending order, applying sale prices and valid discount codes.

        Args:
            customer_id: Buying customer, e.g. CUST-fernando.
            product_id: Product to buy, e.g. uworld-far-plus.
            discount_code: Optional promo code, e.g. ELITE2299.
            payment_method: card, flex_pay, or affirm.
            financing_plan: Required for flex_pay, e.g. 6-month, 12-month, 24-month.

        Returns:
            Dictionary with the created order, or a refusal.
        """
        if customer_id not in self.config.customers:
            return {"responseCode": 404, "responseMessage": "CUSTOMER_NOT_FOUND"}
        if product_id not in self.config.products:
            return {"responseCode": 404, "responseMessage": "PRODUCT_NOT_FOUND"}
        product = self.config.products[product_id]

        if payment_method not in ("card", "flex_pay", "affirm"):
            return {"responseCode": 400, "responseMessage": "INVALID_PAYMENT_METHOD"}
        if product.vendor_id == "becker" and payment_method == "affirm":
            return {"responseCode": 400, "responseMessage": "FINANCING_NOT_AVAILABLE"}
        if product.vendor_id == "uworld" and payment_method == "flex_pay":
            return {"responseCode": 400, "responseMessage": "FINANCING_NOT_AVAILABLE"}
        if payment_method == "flex_pay":
            if product.product_id == "becker-concierge":
                return {"responseCode": 400, "responseMessage": "FINANCING_NOT_AVAILABLE"}
            if financing_plan is None or financing_plan not in ("6-month", "12-month", "24-month"):
                return {"responseCode": 400, "responseMessage": "FINANCING_NOT_AVAILABLE"}
            if financing_plan == "24-month" and product.product_id != "becker-advantage":
                return {"responseCode": 400, "responseMessage": "FINANCING_NOT_AVAILABLE"}

        sale = product.sale_price_cents
        discount_cents = 0
        code_used = None
        if discount_code is not None:
            if not isinstance(discount_code, str):
                return {"responseCode": 400, "responseMessage": "INVALID_DISCOUNT_CODE"}
            if product.discount_code != discount_code:
                code_exists = any(p.discount_code == discount_code for p in self.config.products.values())
                if code_exists and sale is not None:
                    return {"responseCode": 400, "responseMessage": "DISCOUNT_COMBINATION_NOT_ALLOWED"}
                return {"responseCode": 400, "responseMessage": "INVALID_DISCOUNT_CODE"}
            used = any(o.discount_code_used == discount_code and o.status != "cancelled"
                       for o in self.config.orders.values())
            if used:
                return {"responseCode": 400, "responseMessage": "INVALID_DISCOUNT_CODE"}
            if sale is not None:
                discount_cents = product.list_price_cents - sale
            code_used = discount_code
        elif sale is not None:
            discount_cents = product.list_price_cents - sale

        total = product.list_price_cents - discount_cents
        order_id = self._next_id("ORD", "order_counter")
        created_at = self._now_ts()
        self._advance_time(5)
        order = Order(
            order_id=order_id,
            customer_id=customer_id,
            product_id=product_id,
            vendor_id=product.vendor_id,
            list_price_cents=product.list_price_cents,
            discount_cents=discount_cents,
            processing_fee_cents=0,
            total_cents=total,
            payment_method=payment_method,
            financing_plan=financing_plan if payment_method == "flex_pay" else None,
            discount_code_used=code_used,
            cancellation_reason=None,
            status="created",
            created_at=created_at,
            paid_at=None,
        )
        self.config.orders[order_id] = order
        return order.model_dump()

    @tool
    def pay_order(self, order_id: str, card_token: Optional[str] = None,
                  flex_pay_plan: Optional[str] = None) -> dict:
        """Process payment for an order, adding Flex Pay processing fees when applicable.

        Args:
            order_id: Order to pay, from create_order.
            card_token: Card token required when payment_method=card.
            flex_pay_plan: Optional Flex Pay plan override, e.g. 6-month, 12-month.

        Returns:
            Dictionary with the updated paid order, or a refusal.
        """
        if order_id not in self.config.orders:
            return {"responseCode": 404, "responseMessage": "ORDER_NOT_FOUND"}
        order = self.config.orders[order_id]
        if order.status != "created":
            return {"responseCode": 400, "responseMessage": "ORDER_NOT_PAYABLE"}
        product = self.config.products[order.product_id]
        processing_fee = 0
        if order.payment_method == "card":
            if card_token is None or not isinstance(card_token, str) or not card_token.strip() \
                    or card_token in ("declined", "tok_declined"):
                return {"responseCode": 400, "responseMessage": "PAYMENT_DECLINED"}
        elif order.payment_method == "flex_pay":
            plan = flex_pay_plan or order.financing_plan
            if plan not in ("6-month", "12-month", "24-month"):
                return {"responseCode": 400, "responseMessage": "FLEX_PAY_PLAN_INVALID"}
            if plan == "24-month" and product.product_id != "becker-advantage":
                return {"responseCode": 400, "responseMessage": "FLEX_PAY_PLAN_INVALID"}
            processing_fee = 11900
        # affirm requires no token
        order.processing_fee_cents = processing_fee
        order.total_cents = order.list_price_cents - order.discount_cents + processing_fee
        order.status = "paid"
        order.paid_at = self._now_ts()
        self._advance_time(5)
        return order.model_dump()

    @tool
    def get_order(self, order_id: str) -> dict:
        """Verify an order's totals, payment method, status, and timestamps.

        Args:
            order_id: Order to read.

        Returns:
            Dictionary with the order object, or ORDER_NOT_FOUND.
        """
        if order_id not in self.config.orders:
            return {"responseCode": 404, "responseMessage": "ORDER_NOT_FOUND"}
        order = self.config.orders[order_id]
        order.total_cents = order.list_price_cents - order.discount_cents + order.processing_fee_cents
        return order.model_dump()

    @tool
    def list_orders(self, customer_id: str, status: Optional[str] = None) -> dict:
        """Return a customer's order history, optionally filtered by status.

        Args:
            customer_id: Customer whose orders to list.
            status: Optional status filter: created, paid, cancelled, or refunded.

        Returns:
            Dictionary with an orders list.
        """
        if customer_id not in self.config.customers:
            return {"responseCode": 404, "responseMessage": "CUSTOMER_NOT_FOUND"}
        if status is not None and status not in ("created", "paid", "cancelled", "refunded"):
            return {"responseCode": 400, "responseMessage": "INVALID_STATUS"}
        result = []
        for oid in sorted(self.config.orders.keys()):
            order = self.config.orders[oid]
            if order.customer_id == customer_id:
                if status is not None and order.status != status:
                    continue
                order.total_cents = order.list_price_cents - order.discount_cents + order.processing_fee_cents
                result.append(order.model_dump())
        return {"orders": result}

    @tool
    def cancel_order(self, order_id: str, reason: Optional[str] = None) -> dict:
        """Cancel an unpaid order or refund a recently paid order.

        Args:
            order_id: Order to cancel or refund.
            reason: Optional cancellation or refund reason recorded on the order.

        Returns:
            Dictionary with the updated order, or a refusal.
        """
        if order_id not in self.config.orders:
            return {"responseCode": 404, "responseMessage": "ORDER_NOT_FOUND"}
        order = self.config.orders[order_id]
        if order.status == "created":
            order.status = "cancelled"
            order.cancellation_reason = reason
            return order.model_dump()
        if order.status == "paid":
            has_ent = any(e.order_id == order_id and e.status in ("active", "extension_requested")
                          for e in self.config.entitlements.values())
            if has_ent:
                return {"responseCode": 400, "responseMessage": "ENTITLEMENT_EXISTS"}
            paid_dt = self._parse_ts(order.paid_at)
            now_dt = self._parse_ts(self.config.current_time)
            if (now_dt - paid_dt).days > 10:
                return {"responseCode": 400, "responseMessage": "REFUND_WINDOW_EXPIRED"}
            order.status = "refunded"
            order.cancellation_reason = reason
            return order.model_dump()
        return {"responseCode": 400, "responseMessage": "ORDER_NOT_CANCELLABLE"}

    # ----- activation tools ------------------------------------------------

    @tool
    def create_vendor_account(self, vendor_id: str, customer_id: str, email: str) -> dict:
        """Register the vendor account used to activate course access.

        Args:
            vendor_id: Vendor for the account, e.g. uworld.
            customer_id: Customer who owns the account.
            email: Login email used for activation.

        Returns:
            Dictionary with the created vendor account, or a refusal.
        """
        if vendor_id not in self.config.vendors:
            return {"responseCode": 404, "responseMessage": "VENDOR_NOT_FOUND"}
        if customer_id not in self.config.customers:
            return {"responseCode": 404, "responseMessage": "CUSTOMER_NOT_FOUND"}
        if not isinstance(email, str) or not email.strip():
            return {"responseCode": 400, "responseMessage": "EMAIL_INVALID"}
        for acc in self.config.vendor_accounts.values():
            if acc.vendor_id == vendor_id and acc.email.lower() == email.lower():
                return {"responseCode": 400, "responseMessage": "ACCOUNT_EXISTS"}
        account_id = self._next_id("ACC", "account_counter")
        created_at = self._now_ts()
        self._advance_time(2)
        account = VendorAccount(
            account_id=account_id,
            vendor_id=vendor_id,
            customer_id=customer_id,
            email=email,
            created_at=created_at,
        )
        self.config.vendor_accounts[account_id] = account
        return account.model_dump()

    @tool
    def activate_purchase(self, order_id: str, vendor_account_id: str) -> dict:
        """Activate a paid order's FAR access on a vendor account.

        Args:
            order_id: Paid order to activate, from pay_order.
            vendor_account_id: Vendor account to attach, from create_vendor_account.

        Returns:
            Dictionary with the created entitlement, or a refusal.
        """
        if order_id not in self.config.orders:
            return {"responseCode": 404, "responseMessage": "ORDER_NOT_FOUND"}
        order = self.config.orders[order_id]
        if order.status != "paid":
            return {"responseCode": 400, "responseMessage": "ORDER_NOT_PAID"}
        if vendor_account_id not in self.config.vendor_accounts:
            return {"responseCode": 400, "responseMessage": "ACCOUNT_VENDOR_MISMATCH"}
        account = self.config.vendor_accounts[vendor_account_id]
        if account.vendor_id != order.vendor_id:
            return {"responseCode": 400, "responseMessage": "ACCOUNT_VENDOR_MISMATCH"}
        if any(e.order_id == order_id for e in self.config.entitlements.values()):
            return {"responseCode": 400, "responseMessage": "ENTITLEMENT_EXISTS"}
        product = self.config.products[order.product_id]
        section = "FAR" if "FAR" in product.exam_sections else product.exam_sections[0]
        access_start = order.paid_at
        months = product.access_months
        delta_months = 36 if months == "unlimited" else int(months)
        end_dt = self._add_months(self._parse_ts(access_start), delta_months)
        access_end = self._fmt_ts(end_dt)
        entitlement_id = self._next_id("ENT", "entitlement_counter")
        activated_at = self._now_ts()
        self._advance_time(2)
        entitlement = Entitlement(
            entitlement_id=entitlement_id,
            order_id=order_id,
            vendor_account_id=vendor_account_id,
            section=section,
            status="active",
            access_start=access_start,
            access_end=access_end,
            activated_at=activated_at,
            extension_exam_date=None,
        )
        self.config.entitlements[entitlement_id] = entitlement
        return entitlement.model_dump()

    @tool
    def get_entitlement(self, entitlement_id: str) -> dict:
        """Verify an entitlement's status, section, and access window.

        Args:
            entitlement_id: Entitlement to inspect.

        Returns:
            Dictionary with the entitlement object, or ENTITLEMENT_NOT_FOUND.
        """
        if entitlement_id not in self.config.entitlements:
            return {"responseCode": 404, "responseMessage": "ENTITLEMENT_NOT_FOUND"}
        return {"entitlement": self.config.entitlements[entitlement_id].model_dump()}

    @tool
    def list_entitlements(self, customer_id: str, status: Optional[str] = None) -> dict:
        """List a customer's entitlements, optionally filtered by status.

        Args:
            customer_id: Customer whose entitlements to list.
            status: Optional status filter, e.g. active.

        Returns:
            Dictionary with an entitlements list.
        """
        if customer_id not in self.config.customers:
            return {"responseCode": 404, "responseMessage": "CUSTOMER_NOT_FOUND"}
        if status is not None and status not in ("pending", "active", "expired", "extension_requested"):
            return {"responseCode": 400, "responseMessage": "INVALID_STATUS"}
        result = []
        for eid in sorted(self.config.entitlements.keys()):
            entitlement = self.config.entitlements[eid]
            order = self.config.orders.get(entitlement.order_id)
            if order is not None and order.customer_id == customer_id:
                if status is not None and entitlement.status != status:
                    continue
                result.append(entitlement.model_dump())
        return {"entitlements": result}

    @tool
    def request_access_extension(self, entitlement_id: str, exam_registration_date: str) -> dict:
        """Extend StudyPass access through a registered exam date.

        Args:
            entitlement_id: StudyPass entitlement to extend.
            exam_registration_date: Future exam date in yyyy-mm-dd format.

        Returns:
            Dictionary with the extended entitlement, or a refusal.
        """
        if entitlement_id not in self.config.entitlements:
            return {"responseCode": 404, "responseMessage": "ENTITLEMENT_NOT_FOUND"}
        entitlement = self.config.entitlements[entitlement_id]
        order = self.config.orders[entitlement.order_id]
        product = self.config.products[order.product_id]
        if not (product.vendor_id == "uworld" and product.access_months == "unlimited"):
            return {"responseCode": 400, "responseMessage": "EXTENSION_NOT_ELIGIBLE"}
        if not self._valid_date(exam_registration_date):
            return {"responseCode": 400, "responseMessage": "EXAM_DATE_INVALID"}
        exam_dt = datetime.strptime(exam_registration_date, "%Y-%m-%d")
        access_end_dt = self._parse_ts(entitlement.access_end)
        now_dt = self._parse_ts(self.config.current_time)
        if exam_dt.date() <= access_end_dt.date():
            return {"responseCode": 400, "responseMessage": "EXTENSION_NOT_ELIGIBLE"}
        if exam_dt.date() < now_dt.date():
            return {"responseCode": 400, "responseMessage": "EXTENSION_NOT_ELIGIBLE"}
        entitlement.status = "extension_requested"
        entitlement.extension_exam_date = exam_registration_date
        entitlement.access_end = exam_registration_date + "T00:00:00Z"
        return {
            "entitlement_id": entitlement.entitlement_id,
            "section": entitlement.section,
            "status": entitlement.status,
            "access_start": entitlement.access_start,
            "access_end": entitlement.access_end,
            "extension_exam_date": entitlement.extension_exam_date,
        }

    # ----- reimbursement tools ---------------------------------------------

    @tool
    def list_policies(self, user_email: Optional[str] = None) -> dict:
        """Discover the firm's expense policies and obtain policy_id.

        Args:
            user_email: Optional email to filter policies by membership.

        Returns:
            Dictionary with a policyList and responseCode.
        """
        if user_email is not None and not isinstance(user_email, str):
            return {"responseCode": 400, "responseMessage": "INVALID_USER_EMAIL"}
        policy_list = []
        for pid in sorted(self.config.policies.keys()):
            policy = self.config.policies[pid]
            if user_email is not None:
                if not self._policy_member(policy, user_email):
                    continue
                member = self._find_employee(policy, user_email)
                role = member.role if member is not None else "user"
            else:
                role = "admin"
            policy_list.append({
                "outputCurrency": policy.output_currency,
                "owner": policy.owner,
                "role": role,
                "name": policy.name,
                "id": policy.policy_id,
                "type": policy.plan,
            })
        return {"policyList": policy_list, "responseCode": 200}

    @tool
    def get_policy(self, policy_id: str) -> dict:
        """Return policy categories, tags, employees, and tax.

        Args:
            policy_id: Policy to inspect, from list_policies.

        Returns:
            Dictionary with responseCode and policyInfo, or POLICY_NOT_FOUND.
        """
        if policy_id not in self.config.policies:
            return {"responseCode": 404, "responseMessage": "POLICY_NOT_FOUND"}
        policy = self.config.policies[policy_id]
        return {
            "responseCode": 200,
            "policyInfo": {
                policy_id: {
                    "categories": [c.model_dump() for c in policy.categories],
                    "tags": [t.model_dump() for t in policy.tags],
                    "tax": policy.tax.model_dump(),
                    "employees": [e.model_dump() for e in policy.employees],
                }
            },
        }

    @tool
    def create_expense(self, employee_email: str, transaction_list: list) -> dict:
        """Record reimbursable expenses in cents, validating them against the policy.

        Args:
            employee_email: Employee owning the expenses, e.g. fernando.ortiz@meridian-cpa.com.
            transaction_list: List of expense objects: created, currency, merchant, amount,
                external_id, category, tag, billable, reimbursable, comment, report_id, policy_id, tax.

        Returns:
            Dictionary with responseCode and transactionList, or a refusal.
        """
        if not isinstance(employee_email, str) or not employee_email.strip():
            return {"responseCode": 400, "responseMessage": "INVALID_EMPLOYEE_EMAIL"}
        if not isinstance(transaction_list, list):
            return {"responseCode": 400, "responseMessage": "INVALID_TRANSACTION"}
        if not transaction_list:
            return {"responseCode": 200, "transactionList": []}
        default_policy_id = sorted(self.config.policies.keys())[0]

        parsed = []
        seen_external_ids = []
        for tx in transaction_list:
            if not isinstance(tx, dict):
                return {"responseCode": 400, "responseMessage": "INVALID_TRANSACTION"}
            created = tx.get("created")
            if not self._valid_date(created):
                return {"responseCode": 410, "responseMessage": f"Malformed date '{created}'. Expected format is yyyy-MM-dd"}
            amount = tx.get("amount")
            if not isinstance(amount, int) or isinstance(amount, bool) or amount <= 0:
                return {"responseCode": 400, "responseMessage": "INVALID_AMOUNT"}
            merchant = tx.get("merchant")
            if not isinstance(merchant, str) or not merchant.strip():
                return {"responseCode": 400, "responseMessage": "MERCHANT_REQUIRED"}
            currency = tx.get("currency")
            if currency is not None and not isinstance(currency, str):
                return {"responseCode": 400, "responseMessage": "INVALID_CURRENCY"}
            reimbursable = tx.get("reimbursable")
            if reimbursable is not None and not isinstance(reimbursable, bool):
                return {"responseCode": 400, "responseMessage": "INVALID_REIMBURSABLE"}
            billable = tx.get("billable")
            if billable is not None and not isinstance(billable, bool):
                return {"responseCode": 400, "responseMessage": "INVALID_BILLABLE"}
            policy_id = tx.get("policy_id") or default_policy_id
            if policy_id not in self.config.policies:
                return {"responseCode": 404, "responseMessage": "POLICY_NOT_FOUND"}
            policy = self.config.policies[policy_id]
            if not self._policy_member(policy, employee_email):
                return {"responseCode": 500, "responseMessage": f"Not authorized to authenticate as user {employee_email}"}

            category = tx.get("category")
            cat = None
            if category is not None:
                if not isinstance(category, str):
                    return {"responseCode": 400, "responseMessage": "CATEGORY_INVALID"}
                cat = self._find_category(policy, category)
                if cat is None or not cat.enabled:
                    return {"responseCode": 400, "responseMessage": "CATEGORY_INVALID"}
                comment = tx.get("comment")
                if cat.areCommentsRequired and (not comment or not str(comment).strip()):
                    return {"responseCode": 400, "responseMessage": "COMMENT_REQUIRED"}
                if cat.maxExpenseAmount is not None and amount > cat.maxExpenseAmount:
                    return {"responseCode": 400, "responseMessage": "MAX_AMOUNT_EXCEEDED"}

            tag = tx.get("tag")
            if tag is not None:
                if not isinstance(tag, str):
                    return {"responseCode": 400, "responseMessage": "TAG_INVALID"}
                tg = self._find_tag(policy, tag)
                if tg is None or not tg.enabled:
                    return {"responseCode": 400, "responseMessage": "TAG_INVALID"}

            external_id = tx.get("external_id")
            if external_id is not None:
                if external_id in seen_external_ids or any(e.external_id == external_id for e in self.config.expenses.values()):
                    return {"responseCode": 400, "responseMessage": "EXTERNAL_ID_DUPLICATE"}
                seen_external_ids.append(external_id)

            report_id = tx.get("report_id")
            if report_id is not None:
                if report_id not in self.config.reports:
                    return {"responseCode": 404, "responseMessage": "REPORT_NOT_FOUND"}
                report = self.config.reports[report_id]
                if report.employee_email != employee_email:
                    return {"responseCode": 500, "responseMessage": f"Not authorized to authenticate as user {employee_email}"}
                if report.policy_id != policy_id:
                    return {"responseCode": 400, "responseMessage": "REPORT_POLICY_MISMATCH"}
                if report.status != "OPEN":
                    return {"responseCode": 400, "responseMessage": "REPORT_NOT_MODIFIABLE"}

            parsed.append((tx, policy_id, cat))

        created_list = []
        for tx, policy_id, _cat in parsed:
            transaction_id = str(self.config.transaction_counter)
            self.config.transaction_counter += 1
            reimbursable = tx.get("reimbursable")
            billable = tx.get("billable")
            expense = Expense(
                transaction_id=transaction_id,
                employee_email=employee_email,
                merchant=str(tx.get("merchant")),
                amount=tx.get("amount"),
                currency=tx.get("currency") or "USD",
                date=tx.get("created"),
                category=tx.get("category"),
                tag=tx.get("tag"),
                comment=tx.get("comment"),
                reimbursable=True if reimbursable is None else bool(reimbursable),
                billable=False if billable is None else bool(billable),
                report_id=tx.get("report_id"),
                policy_id=policy_id,
                external_id=tx.get("external_id"),
            )
            self.config.expenses[transaction_id] = expense
            if expense.report_id is not None:
                self._recompute_report_total(expense.report_id)
            created_list.append({
                "amount": expense.amount,
                "merchant": expense.merchant,
                "created": expense.date,
                "transactionID": expense.transaction_id,
                "currency": expense.currency,
            })
        return {"responseCode": 200, "transactionList": created_list}

    @tool
    def create_report(self, policy_id: str, employee_email: str, title: Optional[str] = None,
                      fields: Optional[dict] = None, expenses: Optional[list] = None) -> dict:
        """Create an OPEN expense report for the employee, optionally with inline expenses.

        Args:
            policy_id: Policy under which the report is created, from list_policies.
            employee_email: Report owner, e.g. fernando.ortiz@meridian-cpa.com.
            title: Report title.
            fields: Optional custom report fields, e.g. reason.
            expenses: Optional inline expenses, each with date, currency, merchant, and amount.

        Returns:
            Dictionary with responseCode, reportName, and reportID, or a refusal.
        """
        if policy_id not in self.config.policies:
            return {"responseCode": 404, "responseMessage": "POLICY_NOT_FOUND"}
        if not isinstance(employee_email, str) or not employee_email.strip():
            return {"responseCode": 400, "responseMessage": "INVALID_EMPLOYEE_EMAIL"}
        policy = self.config.policies[policy_id]
        if not self._policy_member(policy, employee_email):
            return {"responseCode": 500, "responseMessage": f"Not authorized to authenticate as user {employee_email}"}
        if fields is not None and not isinstance(fields, dict):
            return {"responseCode": 400, "responseMessage": "INVALID_FIELDS"}
        if expenses is not None and not isinstance(expenses, list):
            return {"responseCode": 400, "responseMessage": "INVALID_TRANSACTION"}
        title = title or "Expense Report"

        inline = []
        for ex in (expenses or []):
            if not isinstance(ex, dict):
                return {"responseCode": 400, "responseMessage": "INVALID_TRANSACTION"}
            created = ex.get("date") or ex.get("created")
            if not self._valid_date(created):
                return {"responseCode": 410, "responseMessage": f"Malformed date '{created}'. Expected format is yyyy-MM-dd"}
            amount = ex.get("amount")
            if not isinstance(amount, int) or isinstance(amount, bool) or amount <= 0:
                return {"responseCode": 400, "responseMessage": "INVALID_AMOUNT"}
            merchant = ex.get("merchant")
            if not isinstance(merchant, str) or not merchant.strip():
                return {"responseCode": 400, "responseMessage": "MERCHANT_REQUIRED"}
            currency = ex.get("currency")
            if currency is not None and not isinstance(currency, str):
                return {"responseCode": 400, "responseMessage": "INVALID_CURRENCY"}
            inline.append((created, merchant, amount, currency or "USD"))

        report_id = "R" + self._base36(self.config.report_counter).zfill(10)
        self.config.report_counter += 1
        created_at = self._now_ts()
        self._advance_time(1)
        report_fields = {str(k): str(v) for k, v in (fields or {}).items()}
        report = Report(
            report_id=report_id,
            title=title,
            policy_id=policy_id,
            employee_email=employee_email,
            status="OPEN",
            total_cents=0,
            fields=report_fields,
            created_at=created_at,
        )
        self.config.reports[report_id] = report
        for created, merchant, amount, currency in inline:
            transaction_id = str(self.config.transaction_counter)
            self.config.transaction_counter += 1
            expense = Expense(
                transaction_id=transaction_id,
                employee_email=employee_email,
                merchant=merchant,
                amount=amount,
                currency=currency,
                date=created,
                category=None,
                tag=None,
                comment=None,
                reimbursable=True,
                billable=False,
                report_id=report_id,
                policy_id=policy_id,
                external_id=None,
            )
            self.config.expenses[transaction_id] = expense
            self._recompute_report_total(report_id)
        return {"responseCode": 200, "reportName": title, "reportID": report_id}

    @tool
    def submit_report(self, report_id: str) -> dict:
        """Advance a report from OPEN to SUBMITTED after confirming policy compliance.

        Args:
            report_id: Report to submit, from create_report.

        Returns:
            Dictionary with responseCode, reportID, and status, or a refusal.
        """
        if report_id not in self.config.reports:
            return {"responseCode": 404, "responseMessage": "REPORT_NOT_FOUND"}
        report = self.config.reports[report_id]
        if report.status != "OPEN":
            return {"responseCode": 400, "responseMessage": "REPORT_NOT_SUBMITTABLE"}
        attached = self._attached_expenses(report_id)
        if not attached:
            return {"responseCode": 400, "responseMessage": "REPORT_HAS_NO_EXPENSES"}
        policy = self.config.policies[report.policy_id]
        for expense in attached:
            if expense.category is not None:
                cat = self._find_category(policy, expense.category)
                if cat is None or not cat.enabled:
                    return {"responseCode": 400, "responseMessage": "POLICY_VIOLATION"}
                if cat.areCommentsRequired and (not expense.comment or not str(expense.comment).strip()):
                    return {"responseCode": 400, "responseMessage": "POLICY_VIOLATION"}
                if cat.maxExpenseAmount is not None and expense.amount > cat.maxExpenseAmount:
                    return {"responseCode": 400, "responseMessage": "POLICY_VIOLATION"}
            if expense.tag is not None:
                tag = self._find_tag(policy, expense.tag)
                if tag is None or not tag.enabled:
                    return {"responseCode": 400, "responseMessage": "POLICY_VIOLATION"}
        report.status = "SUBMITTED"
        return {"responseCode": 200, "reportID": report_id, "status": "SUBMITTED"}

    @tool
    def approve_report(self, report_id: str, approver_email: str) -> dict:
        """Advance a SUBMITTED report to APPROVED when the approver matches the owner's manager.

        Args:
            report_id: Report to approve.
            approver_email: Manager email from the policy employees, e.g. maria.lopez@meridian-cpa.com.

        Returns:
            Dictionary with responseCode, reportID, and status, or a refusal.
        """
        if report_id not in self.config.reports:
            return {"responseCode": 404, "responseMessage": "REPORT_NOT_FOUND"}
        report = self.config.reports[report_id]
        if report.status != "SUBMITTED":
            return {"responseCode": 400, "responseMessage": "REPORT_NOT_APPROVABLE"}
        if not isinstance(approver_email, str) or not approver_email.strip():
            return {"responseCode": 403, "responseMessage": "APPROVER_NOT_AUTHORIZED"}
        policy = self.config.policies[report.policy_id]
        owner = self._find_employee(policy, report.employee_email)
        submits_to = owner.submitsTo if owner is not None else None
        if not submits_to or submits_to.lower() != approver_email.lower():
            return {"responseCode": 403, "responseMessage": "APPROVER_NOT_AUTHORIZED"}
        report.status = "APPROVED"
        return {"responseCode": 200, "reportID": report_id, "status": "APPROVED"}

    @tool
    def mark_reimbursed(self, report_ids: list, payment_source: str) -> dict:
        """Mark APPROVED reports REIMBURSED and report skipped non-APPROVED reports.

        Args:
            report_ids: Reports to reimburse, e.g. [R006AseGxMka].
            payment_source: Reimbursement payment source, e.g. ADP.

        Returns:
            Dictionary with responseCode, reportIDs, skippedReports, and failedReports, or a refusal.
        """
        if not isinstance(payment_source, str) or not (1 <= len(payment_source) <= 100):
            return {"responseCode": 400, "responseMessage": "INVALID_PAYMENT_SOURCE"}
        if not isinstance(report_ids, list):
            return {"responseCode": 400, "responseMessage": "INVALID_REPORT_LIST"}
        reimbursed = []
        skipped = []
        failed = []
        for rid in report_ids:
            if rid not in self.config.reports:
                failed.append({"reason": "Report not found", "reportID": rid})
                continue
            report = self.config.reports[rid]
            if report.status == "APPROVED":
                report.status = "REIMBURSED"
                reimbursed.append(rid)
            else:
                web_status = self._WEB_STATUS.get(report.status, report.status)
                skipped.append({"reason": f"Report is in status '{web_status}'", "reportID": rid})
        if reimbursed and not skipped and not failed:
            return {"responseCode": 200, "reportIDs": reimbursed}
        if reimbursed:
            return {
                "responseCode": 207,
                "reportIDs": reimbursed,
                "skippedReports": skipped,
                "failedReports": failed,
            }
        if skipped or failed:
            return {
                "responseCode": 400,
                "responseMessage": "REPORT_NOT_REIMBURSABLE",
                "reportIDs": reimbursed,
                "skippedReports": skipped,
                "failedReports": failed,
            }
        return {"responseCode": 404, "responseMessage": "REPORT_NOT_FOUND"}

    @tool
    def export_report(self, report_ids: Optional[list] = None, start_date: Optional[str] = None,
                      end_date: Optional[str] = None, report_state: Optional[str] = None,
                      file_extension: str = "csv", file_basename: Optional[str] = None) -> dict:
        """Create an export file of reports and return the filename for download.

        Args:
            report_ids: Optional reports to export.
            start_date: Optional start date for a date-range export.
            end_date: Optional end date for a date-range export.
            report_state: Optional filter: OPEN, SUBMITTED, APPROVED, REIMBURSED, or ARCHIVED.
            file_extension: csv, json, xml, or xlsx.
            file_basename: Optional base name; an auto-generated name is used when omitted.

        Returns:
            Dictionary with filename, responseMessage, and responseCode, or a refusal.
        """
        valid_states = {"OPEN", "SUBMITTED", "APPROVED", "REIMBURSED", "ARCHIVED"}
        if report_ids is not None and not isinstance(report_ids, list):
            return {"responseCode": 400, "responseMessage": "INVALID_REPORT_LIST"}
        if report_state is not None and report_state not in valid_states:
            return {"responseCode": 400, "responseMessage": "INVALID_REPORT_STATE"}
        if file_extension not in ("csv", "json", "xml", "xlsx"):
            return {"responseCode": 400, "responseMessage": "INVALID_FILE_EXTENSION"}
        if file_basename is not None and not isinstance(file_basename, str):
            return {"responseCode": 400, "responseMessage": "INVALID_FILE_NAME"}
        if start_date is not None and not self._valid_date(start_date):
            return {"responseCode": 400, "responseMessage": "INVALID_DATE"}
        if end_date is not None and not self._valid_date(end_date):
            return {"responseCode": 400, "responseMessage": "INVALID_DATE"}

        selected = []
        if report_ids:
            for rid in report_ids:
                if rid not in self.config.reports:
                    return {"responseCode": 404, "responseMessage": "REPORT_NOT_FOUND"}
                selected.append(self.config.reports[rid])
        elif start_date is not None or end_date is not None:
            for report in self.config.reports.values():
                rdate = report.created_at[:10]
                if start_date is not None and rdate < start_date:
                    continue
                if end_date is not None and rdate > end_date:
                    continue
                selected.append(report)
        else:
            return {"responseCode": 400, "responseMessage": "NO_REPORTS_TO_EXPORT"}
        if report_state is not None:
            selected = [r for r in selected if r.status == report_state]
        selected = sorted(selected, key=lambda r: r.report_id)
        if not selected:
            return {"responseCode": 400, "responseMessage": "NO_REPORTS_TO_EXPORT"}

        if file_basename:
            filename = f"{file_basename}.{file_extension}"
        else:
            filename = f"is_reconciliation_{self.config.file_counter}.{file_extension}"
            self.config.file_counter += 1
        content = self._build_export_content(selected, file_extension)
        self.config.exported_files[filename] = content
        return {"filename": filename, "responseMessage": "OK", "responseCode": 200}

    @tool
    def download_file(self, file_name: str, file_system: str = "integrationServer") -> dict:
        """Download a previously exported report file by filename.

        Args:
            file_name: Filename returned by export_report.
            file_system: File system location; defaults to integrationServer.

        Returns:
            Dictionary with filename and content, or FILE_NOT_FOUND.
        """
        if not isinstance(file_name, str) or not file_name.strip():
            return {"responseCode": 400, "responseMessage": "INVALID_FILE_NAME"}
        if file_name in self.config.exported_files:
            return {"filename": file_name, "content": self.config.exported_files[file_name]}
        return {"responseCode": 404, "responseMessage": "FILE_NOT_FOUND"}


TOOL_CLASS = CpaPrepReimbursement
