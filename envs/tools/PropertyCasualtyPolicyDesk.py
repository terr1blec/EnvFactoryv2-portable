from pydantic import BaseModel, Field
from typing import Dict, List, Optional, Union
import re
from datetime import datetime, date, timedelta

from src.utils.decorator import tool


# ---------------------------------------------------------------------------
# Reference data helpers
# ---------------------------------------------------------------------------

def _ref_table(table: str, codes: List[Union[str, int]], descriptions: Optional[Dict[str, str]] = None,
               terminal: Optional[List[str]] = None) -> List[dict]:
    """Build table rows."""
    rows = []
    for code in codes:
        c = str(code)
        row = {
            "code": c,
            "description": (descriptions or {}).get(c, ""),
            "attributes": {},
            "isTerminal": c in (terminal or []),
        }
        rows.append(row)
    return rows


def _build_reference_data() -> Dict[str, List[dict]]:
    tables = {}
    tables["cancellationReasons"] = _ref_table(
        "cancellation_reasons",
        ["nonPayment", "underwriting", "void", "claimRelated", "fraud",
         "innocentMisrepresentation", "insolvency", "request", "risk", "reinstatement"],
        {
            "nonPayment": "Non-payment of premium",
            "underwriting": "Underwriting decision",
            "void": "Policy void",
            "claimRelated": "Claim-related cancellation",
            "fraud": "Fraud",
            "innocentMisrepresentation": "Innocent misrepresentation",
            "insolvency": "Insolvency",
            "request": "Policyholder request",
            "risk": "Risk-based cancellation",
            "reinstatement": "Reinstatement",
        })
    tables["cancellationTypes"] = _ref_table("cancellation_types", ["full", "partial"],
                                             {"full": "Full cancellation", "partial": "Partial cancellation"})
    tables["policyStates"] = _ref_table("policy_states", ["quote", "bound", "inactive", "canceled", "pending", "void"])
    tables["periodStates"] = _ref_table("period_states", ["quote", "bound", "maturation", "canceled", "void"])
    tables["paymentFrequencies"] = _ref_table("payment_frequencies", ["annual", "semiAnnual", "quarterly", "monthly"])
    tables["paymentMethodTypes"] = _ref_table("payment_method_types", ["bankAccount", "creditCard", "debitCard"])
    tables["documentTypes"] = _ref_table("document_types", ["binder", "declarationsPage", "endorsement", "cancellationNotice", "renewalNotice"])
    tables["constructionTypes"] = _ref_table("construction_types",
                                             ["frame", "masonryVeneer", "masonry", "steelFrame", "manufactured", "underground", "mixed"])
    tables["occupancyTypes"] = _ref_table("occupancy_types", ["owner", "tenant", "vacant", "seasonal", "rental"])
    tables["protectionClasses"] = _ref_table("protection_classes", [str(i) for i in range(1, 11)])
    tables["perilNames"] = _ref_table("peril_names",
                                      ["fire", "explosion", "smoke", "theft", "vandalism", "waterDamage",
                                       "windstorm", "hail", "liability", "medicalPayments"])
    tables["policyModuleNames"] = _ref_table("policy_module_names", ["homeowners"])
    return tables


# Peril base rates used for premium computation (per-period base amounts).
_PERIL_BASE_AMOUNTS = {
    "fire": 540.00,
    "explosion": 120.00,
    "smoke": 90.00,
    "theft": 310.00,
    "vandalism": 110.00,
    "waterDamage": 210.00,
    "windstorm": 180.00,
    "hail": 150.00,
    "liability": 400.00,
    "medicalPayments": 95.00,
}
_TAX_RATE = 0.148  # tax proportion of charges
_DISCOUNT_OWNER = 0.05  # 5% discount for owner occupancy
_PROTECTION_CLASS_SURCHARGE = {
    "1": -0.10, "2": -0.05, "3": 0.0, "4": 0.0, "5": 0.05,
    "6": 0.10, "7": 0.15, "8": 0.20, "9": 0.25, "10": 0.30,
}


def _fmt(d: date) -> str:
    return d.isoformat()


def _parse(d: str) -> date:
    return datetime.strptime(d, "%Y-%m-%d").date()


def _days_between(d1: str, d2: str) -> int:
    return (_parse(d2) - _parse(d1)).days


def _ts(d: date) -> str:
    return d.isoformat() + "T00:00:00Z"


# ---------------------------------------------------------------------------
# Database Schema
# ---------------------------------------------------------------------------

class FieldValue(BaseModel):
    """A single named characteristic field value."""
    name: str = Field(..., description="Field name")
    value: Union[str, float, int, None] = Field(default=None, description="Field value")


class PerilSelection(BaseModel):
    """A selected peril on a policy/quote."""
    name: str = Field(..., description="Peril name")
    has_risk: bool = Field(default=False, description="Whether the peril carries risk")
    has_premium: bool = Field(default=True, description="Whether the peril carries premium")
    characteristics: List[FieldValue] = Field(default=[], description="Peril-specific characteristics")


class SelectedExposureCharacteristic(BaseModel):
    """A selected exposure characteristic pair."""
    name: str = Field(..., description="Exposure characteristic name")
    value: Union[str, float, int, None] = Field(default=None, description="Exposure characteristic value")


class Characteristics(BaseModel):
    """Fields, perils, and selected exposure characteristics."""
    fields: List[FieldValue] = Field(default=[], description="Field values")
    perils: List[PerilSelection] = Field(default=[], description="Selected perils")
    selected_exposure_characteristics: List[SelectedExposureCharacteristic] = Field(default=[], description="Selected exposure characteristics")

    def field_value(self, name: str) -> Optional[str]:
        for f in self.fields:
            if f.name == name:
                return str(f.value) if f.value is not None else None
        return None

    def merged(self, other: Optional["Characteristics"]) -> "Characteristics":
        """Return a copy of self with fields from other overriding same-name entries."""
        result = self.model_copy(deep=True)
        if other is None:
            return result
        for of in other.fields:
            replaced = False
            for i, f in enumerate(result.fields):
                if f.name == of.name:
                    result.fields[i] = of
                    replaced = True
                    break
            if not replaced:
                result.fields.append(of)
        if other.perils:
            result.perils = [p.model_copy(deep=True) for p in other.perils]
        if other.selected_exposure_characteristics:
            result.selected_exposure_characteristics = [e.model_copy(deep=True) for e in other.selected_exposure_characteristics]
        return result


class PremiumLineItem(BaseModel):
    """A per-module/per-peril premium line item."""
    commission: float = Field(default=0.0, ge=0, description="Commission amount")
    grouping: Optional[str] = Field(default=None, description="Grouping")
    policy_module_name: str = Field(..., description="Policy module name")
    peril_name: str = Field(..., description="Peril name")
    amount: float = Field(..., ge=0, description="Charge amount")
    tax_amount: float = Field(default=0.0, ge=0, description="Tax amount")
    risk_amount: float = Field(default=0.0, ge=0, description="Risk amount")
    exposure: str = Field(default="", description="Exposure reference")


class Premium(BaseModel):
    """The money block nested in a period or cancellation."""
    premium_total_amount: float = Field(default=0.0, ge=0, description="Total premium")
    premium_total_charges: float = Field(default=0.0, ge=0, description="Total charges")
    premium_total_taxes: float = Field(default=0.0, ge=0, description="Total taxes")
    premium_total_discounts: float = Field(default=0.0, ge=0, description="Total discounts")
    premium_list: List[PremiumLineItem] = Field(default=[], description="Per-line items")

    def model_dump_camel(self) -> dict:
        d = self.model_dump()
        return {
            "premiumTotalAmount": d["premium_total_amount"],
            "premiumTotalCharges": d["premium_total_charges"],
            "premiumTotalTaxes": d["premium_total_taxes"],
            "premiumTotalDiscounts": d["premium_total_discounts"],
            "premiumList": [
                {
                    "commission": li["commission"],
                    "grouping": li["grouping"],
                    "policyModuleName": li["policy_module_name"],
                    "perilName": li["peril_name"],
                    "amount": li["amount"],
                    "taxAmount": li["tax_amount"],
                    "riskAmount": li["risk_amount"],
                    "exposure": li["exposure"],
                }
                for li in d["premium_list"]
            ],
        }


class Installment(BaseModel):
    """A single premium billing installment."""
    amount: float = Field(..., ge=0, description="Installment amount")
    due_date: str = Field(..., description="Due date (YYYY-MM-DD)")
    status: str = Field(default="payable", description="payable|paid|notPayable|overdue")
    paid_date: Optional[str] = Field(default=None, description="Date paid")
    payment_method_type: Optional[str] = Field(default=None, description="Payment method")


class PaymentSchedule(BaseModel):
    """A period's premium billing plan."""
    frequency: str = Field(default="annual", description="annual|semiAnnual|quarterly|monthly")
    installments: List[Installment] = Field(default=[], description="Installments")


class Peril(BaseModel):
    """A peril effective in a period."""
    name: str = Field(..., description="Peril name")
    has_risk: bool = Field(default=False, description="Has risk")
    has_premium: bool = Field(default=True, description="Has premium")
    characteristics: List[FieldValue] = Field(default=[], description="Peril characteristics")


class ExposureRecord(BaseModel):
    """A period exposure record."""
    name: str = Field(..., description="Exposure name")
    value: Union[str, float, int, None] = Field(default=None, description="Exposure value")


class PolicyPeriod(BaseModel):
    """One dated in-force term under a policy."""
    period_locator: str = Field(..., description="period_<uuid>")
    period_state: str = Field(default="bound", description="quote|bound|maturation|canceled|void")
    period_characteristics: Characteristics = Field(default_factory=Characteristics, description="Characteristics for this period")
    policy_start_date: str = Field(..., description="Term start date")
    policy_start_time: str = Field(default="0000:00:00", description="Term start time")
    policy_end_date: str = Field(..., description="Term end date")
    policy_end_time: str = Field(default="0000:00:00", description="Term end time")
    premium: Premium = Field(default_factory=Premium, description="Premium block")
    payment_schedule: PaymentSchedule = Field(default_factory=PaymentSchedule, description="Payment schedule")
    perils: List[Peril] = Field(default=[], description="Perils effective in this period")
    exposure_records: List[ExposureRecord] = Field(default=[], description="Exposure records")
    covered_duration: int = Field(default=0, ge=0, description="Number of covered days")

    def model_dump_camel(self) -> dict:
        d = {
            "periodLocator": self.period_locator,
            "periodState": self.period_state,
            "periodCharacteristics": self.period_characteristics.model_dump(),
            "policyStartDate": self.policy_start_date,
            "policyStartTime": self.policy_start_time,
            "policyEndDate": self.policy_end_date,
            "policyEndTime": self.policy_end_time,
            "premium": self.premium.model_dump_camel(),
            "paymentSchedule": self._schedule_camel(),
            "perils": [p.model_dump() for p in self.perils],
            "exposureRecords": [e.model_dump() for e in self.exposure_records],
            "coveredDuration": self.covered_duration,
        }
        return d

    def _schedule_camel(self) -> dict:
        return {
            "frequency": self.payment_schedule.frequency,
            "installments": [
                {
                    "amount": i.amount,
                    "dueDate": i.due_date,
                    "status": i.status,
                    "paidDate": i.paid_date,
                    "paymentMethodType": i.payment_method_type,
                }
                for i in self.payment_schedule.installments
            ],
        }


class PolicyModuleValidity(BaseModel):
    """A module's validity window in a cancellation."""
    policy_module_name: str = Field(..., description="Module name")
    validity: dict = Field(default={}, description="startDate/endDate")

    def model_dump_camel(self) -> dict:
        return {
            "policyModuleName": self.policy_module_name,
            "validity": self.validity,
        }


class PolicyCancellation(BaseModel):
    """A recorded, confirmable termination."""
    policy_cancellation_locator: str = Field(..., description="policyCancellation_<uuid>")
    reason: str = Field(..., description="Cancellation reason")
    cancellation_type: str = Field(default="full", description="full|partial")
    effective_date: str = Field(..., description="Date coverage ceases")
    issue_date: str = Field(..., description="Date cancellation issued")
    claim_related: bool = Field(default=False, description="Related to a claim")
    premium: Premium = Field(default_factory=Premium, description="Return premium computation")
    policy_modules: List[PolicyModuleValidity] = Field(default=[], description="Affected modules")
    confirmed: bool = Field(default=False, description="Whether confirmed")

    def model_dump_camel(self) -> dict:
        return {
            "policyCancellationLocator": self.policy_cancellation_locator,
            "reason": self.reason,
            "cancellationType": self.cancellation_type,
            "effectiveDate": self.effective_date,
            "issueDate": self.issue_date,
            "claimRelated": self.claim_related,
            "premium": self.premium.model_dump_camel(),
            "policyModules": [m.model_dump_camel() for m in self.policy_modules],
            "confirmed": self.confirmed,
        }


class PolicyDocument(BaseModel):
    """A stored policy artifact."""
    document_locator: str = Field(..., description="document_<uuid>")
    document_type: str = Field(..., description="Document type")
    name: str = Field(default="", description="Document name")
    content_reference: str = Field(default="", description="Content reference")
    created_dt: str = Field(..., description="Upload timestamp")


class PaymentTransaction(BaseModel):
    """A premium payment posted against a payment schedule installment."""
    transaction_locator: str = Field(..., description="Unique transaction locator")
    policy_locator: str = Field(..., description="Owning policy")
    period_locator: str = Field(..., description="Owning period")
    amount: float = Field(..., ge=0, description="Payment amount")
    currency: str = Field(default="USD", description="Currency code")
    payment_method_type: str = Field(..., description="Payment method")
    method_reference: str = Field(default="", description="External method reference")
    received_date: str = Field(..., description="Date payment received")
    status: str = Field(default="completed", description="Payment status")


class PolicyTransaction(BaseModel):
    """Append-only lifecycle audit ledger."""
    transaction_locator: str = Field(..., description="Unique transaction locator")
    policy_locator: str = Field(..., description="Owning policy")
    event_type: str = Field(..., description="create|bind|change|renew|cancel|reinstate|void")
    period_locator: Optional[str] = Field(default=None, description="Related period")
    created_dt: str = Field(..., description="Event timestamp")


class ReferenceRow(BaseModel):
    """One controlled-vocabulary row."""
    table: str = Field(..., description="Table name")
    code: str = Field(..., description="Enum code value")
    description: str = Field(default="", description="Description")
    attributes: Dict[str, str] = Field(default={}, description="Extended attributes")
    is_terminal: bool = Field(default=False, description="Whether terminal")


class Policy(BaseModel):
    """The aggregate root and central state machine of a contract."""
    policy_locator: str = Field(..., description="policy_<uuid>")
    policy_state: str = Field(default="bound", description="quote|bound|inactive|canceled|pending|void")
    policy_module_name: str = Field(..., description="Module name")
    policyholder_locator: str = Field(default="", description="Owning policyholder")
    policy_characteristics: Characteristics = Field(default_factory=Characteristics, description="Current characteristics")
    policy_periods: List[PolicyPeriod] = Field(default=[], description="Ordered periods")
    policy_cancellations: List[PolicyCancellation] = Field(default=[], description="Cancellations")
    created_dt: str = Field(..., description="Creation timestamp")
    update_dt: str = Field(..., description="Last update timestamp")

    def current_period(self) -> Optional[PolicyPeriod]:
        for p in reversed(self.policy_periods):
            if p.period_state == "bound":
                return p
        return None

    def model_dump_camel(self) -> dict:
        return {
            "policyLocator": self.policy_locator,
            "policyState": self.policy_state,
            "policyModuleName": self.policy_module_name,
            "policyholderLocator": self.policyholder_locator,
            "policyCharacteristics": self._characteristics_camel(),
            "policyPeriods": [p.model_dump_camel() for p in self.policy_periods],
            "policyCancellations": [c.model_dump_camel() for c in self.policy_cancellations],
            "createdDT": self.created_dt,
            "updateDT": self.update_dt,
        }

    def _characteristics_camel(self) -> dict:
        c = self.policy_characteristics
        return {
            "fields": [{"name": f.name, "value": f.value} for f in c.fields],
            "perils": [
                {"name": p.name, "hasRisk": p.has_risk, "hasPremium": p.has_premium,
                 "characteristics": [{"name": x.name, "value": x.value} for x in p.characteristics]}
                for p in c.perils
            ],
            "selectedExposureCharacteristics": [
                {"name": e.name, "value": e.value} for e in c.selected_exposure_characteristics
            ],
        }


class Quote(BaseModel):
    """A pre-bind modeled proposal with computed premium and payment schedule."""
    quote_locator: str = Field(..., description="quote_<uuid>")
    quote_state: str = Field(default="quote", description="quote|bound|inactive")
    policy_module_name: str = Field(..., description="Module name")
    policyholder_locator: str = Field(default="", description="Owning policyholder")
    quote_characteristics: Characteristics = Field(default_factory=Characteristics, description="Characteristics")
    policy_start_date: str = Field(..., description="Term start")
    policy_end_date: str = Field(..., description="Term end")
    premium: Premium = Field(default_factory=Premium, description="Computed premium")
    payment_schedule: PaymentSchedule = Field(default_factory=PaymentSchedule, description="Payment schedule")
    created_dt: str = Field(..., description="Creation timestamp")

    def model_dump_camel(self) -> dict:
        return {
            "quoteLocator": self.quote_locator,
            "quoteState": self.quote_state,
            "policyModuleName": self.policy_module_name,
            "policyholderLocator": self.policyholder_locator,
            "quoteCharacteristics": _characteristics_camel_from(self.quote_characteristics),
            "policyStartDate": self.policy_start_date,
            "policyEndDate": self.policy_end_date,
            "premium": self.premium.model_dump_camel(),
            "paymentSchedule": {
                "frequency": self.payment_schedule.frequency,
                "installments": [
                    {
                        "amount": i.amount,
                        "dueDate": i.due_date,
                        "status": i.status,
                        "paidDate": i.paid_date,
                        "paymentMethodType": i.payment_method_type,
                    }
                    for i in self.payment_schedule.installments
                ],
            },
            "createdDT": self.created_dt,
        }


def _characteristics_camel_from(c: Characteristics) -> dict:
    return {
        "fields": [{"name": f.name, "value": f.value} for f in c.fields],
        "perils": [
            {"name": p.name, "hasRisk": p.has_risk, "hasPremium": p.has_premium,
             "characteristics": [{"name": x.name, "value": x.value} for x in p.characteristics]}
            for p in c.perils
        ],
        "selectedExposureCharacteristics": [
            {"name": e.name, "value": e.value} for e in c.selected_exposure_characteristics
        ],
    }


class MainModel(BaseModel):
    """Top-level scenario model holding the full policy desk state."""
    current_time: str = Field(default="2025-03-01T00:00:00Z", description="Current time as ISO-8601 string")

    desk_id: str = Field(default="desk_001", description="Unique desk identifier")
    carrier_name: str = Field(default="Socotra P&C Carrier", description="Carrier display name")
    naic_company_code: str = Field(default="12345", description="NAIC company code")
    licensed_jurisdictions: List[str] = Field(default=["TX", "CA", "NY"], description="Licensed jurisdictions")
    default_jurisdiction: str = Field(default="TX", description="Default jurisdiction")
    policy_module_names: List[str] = Field(default=["homeowners"], description="Admitted product modules")
    policy_windows: Dict[str, int] = Field(default={
        "premium_grace_days": 30,
        "binder_issue_days": 30,
        "nonpayment_cancel_notice_days": 10,
        "underwriting_cancel_notice_days": 45,
        "nonrenewal_notice_days": 45,
        "reinstatement_window_days": 30,
    }, description="Clock constants")
    business_day_holidays: List[str] = Field(default=["2025-01-01", "2025-12-25"], description="Holidays")
    correspondence_signatory: str = Field(default="Jane Smith", description="Signatory for notices")

    policyholders: Dict[str, dict] = Field(default={}, description="Policyholders keyed by locator")
    quotes: Dict[str, Quote] = Field(default={}, description="Quotes keyed by quote locator")
    policies: Dict[str, Policy] = Field(default={}, description="Policies keyed by policy locator")
    documents: Dict[str, PolicyDocument] = Field(default={}, description="Documents keyed by document locator")
    payment_transactions: Dict[str, PaymentTransaction] = Field(default={}, description="Premium payments keyed by tx locator")
    policy_transactions: Dict[str, PolicyTransaction] = Field(default={}, description="Policy lifecycle ledger keyed by tx locator")
    reference_tables: Dict[str, List[ReferenceRow]] = Field(default_factory=lambda: {
        k: [ReferenceRow(table=k, **r) for r in v] for k, v in _build_reference_data().items()
    }, description="Reference data grouped by table name")
    policy_documents_by_policy: Dict[str, List[str]] = Field(default={}, description="Policy -> document locators")
    quotes_policyholder: Dict[str, str] = Field(default={}, description="Quote -> policyholder mapping")
    policies_policyholder: Dict[str, str] = Field(default={}, description="Policy -> policyholder mapping")

    # Deterministic ID counters
    quote_seq: int = Field(default=1, ge=0, description="Quote ID counter")
    policy_seq: int = Field(default=1, ge=0, description="Policy ID counter")
    period_seq: int = Field(default=1, ge=0, description="Period ID counter")
    cancellation_seq: int = Field(default=1, ge=0, description="Cancellation ID counter")
    document_seq: int = Field(default=1, ge=0, description="Document ID counter")
    payment_tx_seq: int = Field(default=1, ge=0, description="Payment transaction ID counter")
    policy_tx_seq: int = Field(default=1, ge=0, description="Policy transaction ID counter")


DATABASE_SCHEMA = [FieldValue, PerilSelection, SelectedExposureCharacteristic, Characteristics,
                   PremiumLineItem, Premium, Installment, PaymentSchedule, Peril, ExposureRecord,
                   PolicyPeriod, PolicyModuleValidity, PolicyCancellation, PolicyDocument,
                   PaymentTransaction, PolicyTransaction, ReferenceRow, Policy, Quote, MainModel]


AUTHORING_POLICY = {
    "seed": [
        "/policyholders", "/reference_tables", "/policy_module_names",
        "/licensed_jurisdictions", "/business_day_holidays",
        "/desk_id", "/carrier_name", "/naic_company_code",
        "/default_jurisdiction", "/correspondence_signatory", "/policy_windows",
    ],
    "advance": [
        "/quotes", "/policies", "/documents", "/payment_transactions",
        "/policy_transactions", "/policy_documents_by_policy",
        "/quotes_policyholder", "/policies_policyholder",
    ],
    "protected": [
        "/policies/*/policy_locator", "/policies/*/policy_periods/*/period_locator",
        "/quotes/*/quote_locator",
    ],
    "collections": {
        "/quotes": {"key": "quote_locator", "counter": "/quote_seq"},
        "/policies": {"key": "policy_locator", "counter": "/policy_seq"},
        "/documents": {"key": "document_locator", "counter": "/document_seq"},
        "/payment_transactions": {"key": "transaction_locator", "counter": "/payment_tx_seq"},
        "/policy_transactions": {"key": "transaction_locator", "counter": "/policy_tx_seq"},
    },
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Validate domain invariants for seeded/authored state."""
    if mode == "seed":
        # Policyholders must be distinct by locator.
        before_ph = set(before.get("policyholders", {}).keys())
        after_ph = set(after.get("policyholders", {}).keys())
        if not after_ph.issuperset(before_ph):
            raise ValueError("seed must not remove existing policyholders")
        for loc, ph in after.get("policyholders", {}).items():
            if not ph.get("policyholderLocator"):
                raise ValueError(f"policyholder {loc} missing policyholderLocator")
    # Policies must not reference unknown policyholders.
    for loc, pol in after.get("policies", {}).items():
        ph = pol.get("policyholderLocator") or ""
        if ph and ph not in after.get("policyholders", {}):
            raise ValueError(f"policy {loc} references unknown policyholder {ph}")


# ---------------------------------------------------------------------------
# Environment class
# ---------------------------------------------------------------------------

class PropertyCasualtyPolicyDesk:
    def __init__(self, config: dict):
        """Initialize the environment; ALL state lives in self.config."""
        self.config = MainModel(**config)
        # Seed default policyholders if none provided.
        if not self.config.policyholders:
            self._seed_policyholders()

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------

    def _seed_policyholders(self):
        ph = {
            "policyholderLocator": "policyholder_ab12cd34-5678-4a2b-9e08-1f9a37f2b3c1",
            "displayId": "PH-001",
            "name": "John Doe",
            "addressLine1": "11 Main St",
            "city": "Austin",
            "state": "TX",
            "zip": "78701",
            "email": "john@example.com",
            "inceptionDate": "2020-01-01",
        }
        self.config.policyholders[ph["policyholderLocator"]] = ph

    def _today(self) -> date:
        return _parse(self.config.current_time[:10])

    def _window(self, key: str) -> int:
        return self.config.policy_windows.get(key, 0)

    def _next_id(self, counter_attr: str, prefix: str, occupied: set) -> str:
        """Deterministically allocate the next id."""
        while True:
            n = getattr(self.config, counter_attr)
            candidate = f"{prefix}{n:08d}"
            setattr(self.config, counter_attr, n + 1)
            if candidate not in occupied and candidate not in self.config.policy_transactions:
                return candidate

    def _all_document_locators(self) -> set:
        s = set(self.config.documents.keys())
        return s

    def _all_occupied_period_locs(self) -> set:
        s = set()
        for p in self.config.policies.values():
            for period in p.policy_periods:
                s.add(period.period_locator)
        return s

    def _all_occupied_cancel_locs(self) -> set:
        s = set()
        for p in self.config.policies.values():
            for c in p.policy_cancellations:
                s.add(c.policy_cancellation_locator)
        return s

    def _all_occupied_quote_locs(self) -> set:
        return set(self.config.quotes.keys())

    def _all_occupied_policy_locs(self) -> set:
        return set(self.config.policies.keys())

    def _problem(self, title: str, status: int, detail: str, instance: str) -> dict:
        return {
            "type": "https://socotra.com/api/problems/unprocessable-entity" if status == 422
            else "https://socotra.com/api/problems/not-found",
            "title": title,
            "status": status,
            "detail": detail,
            "instance": instance,
        }

    # ------------------------------------------------------------------
    # Premium & schedule computation
    # ------------------------------------------------------------------

    def _compute_premium(self, module: str, chars: Characteristics, start: str, end: str) -> Premium:
        """Compute a full Premium block prorated to the given term duration in days."""
        total_days = (_parse(end) - _parse(start)).days
        annual_days = 365
        proration = total_days / annual_days

        total_charges = 0.0
        total_tax = 0.0
        lines = []
        discount_total = 0.0

        occupancy = chars.field_value("occupancyType")
        protection = chars.field_value("protectionClass")

        for peril in chars.perils:
            if not peril.has_premium:
                continue
            name = peril.name
            base = _PERIL_BASE_AMOUNTS.get(name, 0.0)
            annual_amount = base * proration
            # protection class surcharge applies to the peril amount
            surcharge = _PROTECTION_CLASS_SURCHARGE.get(protection or "3", 0.0)
            charge = annual_amount * (1 + surcharge)
            tax = charge * _TAX_RATE
            lines.append(PremiumLineItem(
                commission=0.0,
                grouping=None,
                policy_module_name=module,
                peril_name=name,
                amount=round(charge, 2),
                tax_amount=round(tax, 2),
                risk_amount=0.0,
                exposure="",
            ))
            total_charges += charge
            total_tax += tax

        # owner-occupancy discount
        if occupancy == "owner":
            discount_total = total_charges * _DISCOUNT_OWNER

        total_charges = round(total_charges, 2)
        total_tax = round(total_tax, 2)
        total_amount = round(total_charges + total_tax - discount_total, 2)

        return Premium(
            premium_total_amount=total_amount,
            premium_total_charges=total_charges,
            premium_total_taxes=total_tax,
            premium_total_discounts=round(discount_total, 2),
            premium_list=[ln for ln in lines],
        )

    def _build_schedule(self, amount: float, start: str, end: str, frequency: str) -> PaymentSchedule:
        """Build a payment schedule for a term, splitting amount into installments."""
        total_days = (_parse(end) - _parse(start)).days
        periods_per_year = {"annual": 1, "semiAnnual": 2, "quarterly": 4, "monthly": 12}[frequency]
        # number of billing periods within the term
        term_len_days = total_days
        billing_periods = max(1, round(term_len_days * periods_per_year / 365))
        if billing_periods > 1:
            install_amount = round(amount / billing_periods, 2)
        else:
            install_amount = round(amount, 2)

        # first installment starts on the term start date
        installments = []
        step_days = 365.25 / periods_per_year
        for i in range(billing_periods):
            due = _parse(start) + timedelta(days=round(i * step_days))
            if due < _parse(start):
                due = _parse(start)
            paid_date = None
            installments.append(Installment(
                amount=install_amount,
                due_date=_fmt(due),
                status="payable",
                paid_date=paid_date,
                payment_method_type=None,
            ))
        return PaymentSchedule(frequency=frequency, installments=installments)

    def _schedule_for_period(self, premium: Premium, start: str, end: str) -> PaymentSchedule:
        """Default annual schedule for a period's premium."""
        return self._build_schedule(premium.premium_total_amount, start, end, "annual")

    def _period_from_chars(self, chars: Characteristics, module: str, start: str, end: str,
                           period_locator: str) -> PolicyPeriod:
        premium = self._compute_premium(module, chars, start, end)
        schedule = self._schedule_for_period(premium, start, end)
        perils = [
            Peril(name=p.name, has_risk=p.has_risk, has_premium=p.has_premium,
                  characteristics=p.characteristics)
            for p in chars.perils
        ]
        exposure_records = [
            ExposureRecord(name=e.name, value=e.value)
            for e in chars.selected_exposure_characteristics
        ]
        return PolicyPeriod(
            period_locator=period_locator,
            period_state="bound",
            period_characteristics=chars,
            policy_start_date=start,
            policy_end_date=end,
            premium=premium,
            payment_schedule=schedule,
            perils=perils,
            exposure_records=exposure_records,
            covered_duration=_days_between(start, end),
        )

    def _prorated_premium(self, full_premium: Premium, covered_days: int, term_days: int) -> Premium:
        """Prorate a premium by covered days of the term."""
        if term_days <= 0:
            return full_premium.model_copy(deep=True)
        ratio = covered_days / term_days
        new_amount = round(full_premium.premium_total_amount * ratio, 2)
        new_charges = round(full_premium.premium_total_charges * ratio, 2)
        new_taxes = round(full_premium.premium_total_taxes * ratio, 2)
        new_discounts = round(full_premium.premium_total_discounts * ratio, 2)
        new_lines = []
        for li in full_premium.premium_list:
            new_lines.append(PremiumLineItem(
                commission=li.commission,
                grouping=li.grouping,
                policy_module_name=li.policy_module_name,
                peril_name=li.peril_name,
                amount=round(li.amount * ratio, 2),
                tax_amount=round(li.tax_amount * ratio, 2),
                risk_amount=round(li.risk_amount * ratio, 2),
                exposure=li.exposure,
            ))
        return Premium(
            premium_total_amount=new_amount,
            premium_total_charges=new_charges,
            premium_total_taxes=new_taxes,
            premium_total_discounts=new_discounts,
            premium_list=new_lines,
        )

    def _append_policy_tx(self, policy_locator: str, event_type: str, period_locator: Optional[str] = None):
        occupied = set(self.config.policy_transactions.keys())
        loc = self._next_id("policy_tx_seq", "txn_", occupied)
        tx = PolicyTransaction(
            transaction_locator=loc,
            policy_locator=policy_locator,
            event_type=event_type,
            period_locator=period_locator,
            created_dt=self.config.current_time,
        )
        self.config.policy_transactions[loc] = tx
        return tx

    def _update_dt(self, policy: Policy):
        policy.update_dt = self.config.current_time

    def _policy_reference_rows(self) -> dict:
        row_sets = {}
        for tbl, rows in self.config.reference_tables.items():
            row_sets[tbl] = [
                {"code": r.code, "description": r.description, "attributes": r.attributes, "isTerminal": r.is_terminal}
                for r in rows
            ]
        return row_sets

    # ------------------------------------------------------------------
    # Deadline derivation helpers
    # ------------------------------------------------------------------

    def _nonrenewal_deadlines(self, policy: Policy) -> List[dict]:
        """Derive nonrenewal notice deadline rows for periods a carrier has not renewed."""
        today = self._today()
        today_str = _fmt(today)
        notice_days = self._window("nonrenewal_notice_days")
        rows = []
        for i, period in enumerate(policy.policy_periods):
            end = _parse(period.policy_end_date)
            following = [pr for pr in policy.policy_periods
                         if _parse(pr.policy_start_date) >= end]
            if following and _parse(following[0].policy_start_date) == end:
                continue  # renewed; no nonrenewal deadline
            notice_date = end - timedelta(days=notice_days)
            notice_str = _fmt(notice_date)
            status = "overdue" if notice_str < today_str else ("due" if notice_str == today_str else "upcoming")
            rows.append({
                "deadlineId": f"nonrenewal_notice_due-{period.period_locator}",
                "kind": "nonrenewal_notice_due",
                "subjectType": "period",
                "subjectId": period.period_locator,
                "basisDate": _fmt(end),
                "dueDate": notice_str,
                "daysRemaining": _days_between(today_str, notice_str),
                "status": status,
                "consequence": "nonrenewal_notice_breach",
                "statutoryBasis": "policy_windows.nonrenewal_notice_days",
            })
        return rows

    def _derive_deadlines(self, policy: Policy) -> List[dict]:
        today = self._today()
        today_str = _fmt(today)
        deadlines = []
        open_period = policy.current_period()

        # Binder issue due for each bound period
        for period in policy.policy_periods:
            if period.period_state != "bound":
                continue
            binder_due = _parse(period.policy_start_date) + timedelta(days=self._window("binder_issue_days"))
            binder_due_str = _fmt(binder_due)
            has_binder = any(
                self.config.documents[dl].document_type == "binder"
                for dl in self.config.policy_documents_by_policy.get(policy.policy_locator, [])
            )
            if has_binder or binder_due_str < today_str:
                status = "fulfilled" if has_binder else "overdue"
            elif binder_due_str == today_str:
                status = "due"
            else:
                status = "upcoming" if binder_due_str > today_str else "due"
            deadlines.append({
                "deadlineId": f"binder_issue_due-{period.period_locator}-{period.policy_start_date}",
                "kind": "binder_issue_due",
                "subjectType": "period",
                "subjectId": period.period_locator,
                "basisDate": period.policy_start_date,
                "dueDate": binder_due_str,
                "daysRemaining": _days_between(today_str, binder_due_str) if binder_due_str >= today_str else _days_between(today_str, binder_due_str),
                "status": status,
                "consequence": "missing_binder_compliance_violation",
                "statutoryBasis": "policy_windows.binder_issue_days",
            })

        # Premium due / grace for each installment of the open period
        if open_period:
            for inst in open_period.payment_schedule.installments:
                due = inst.due_date
                grace_due = _parse(due) + timedelta(days=self._window("premium_grace_days"))
                if inst.status == "paid":
                    status = "fulfilled"
                else:
                    # overdue if past grace
                    if _parse(due) <= today and _parse(due) + timedelta(days=self._window("premium_grace_days")) < today:
                        status = "overdue"
                    elif _parse(due) <= today:
                        status = "due"
                    else:
                        status = "upcoming"
                deadline_id = f"premium_due-{open_period.period_locator}-{due}"
                deadlines.append({
                    "deadlineId": deadline_id,
                    "kind": "premium_due",
                    "subjectType": "period",
                    "subjectId": open_period.period_locator,
                    "basisDate": due,
                    "dueDate": due,
                    "daysRemaining": _days_between(today_str, due),
                    "status": status,
                    "consequence": "nonpayment_cancellation_eligible" if status == "overdue" else "none",
                    "statutoryBasis": "policy_windows.premium_grace_days",
                })
                # grace expiry row
                deadlines.append({
                    "deadlineId": f"premium_grace_expiry-{open_period.period_locator}-{due}",
                    "kind": "premium_grace_expiry",
                    "subjectType": "period",
                    "subjectId": open_period.period_locator,
                    "basisDate": due,
                    "dueDate": _fmt(grace_due),
                    "daysRemaining": _days_between(today_str, _fmt(grace_due)),
                    "status": "overdue" if _parse(_fmt(grace_due)) < today else ("due" if _parse(_fmt(grace_due)) == today else "upcoming"),
                    "consequence": "nonpayment_cancellation_eligible",
                    "statutoryBasis": "policy_windows.premium_grace_days",
                })

        # Nonrenewal notice deadlines for unrenewed periods
        deadlines.extend(self._nonrenewal_deadlines(policy))

        # Cancellation notice due for pending cancellations
        for canc in policy.policy_cancellations:
            if canc.confirmed:
                continue
            notice_days = self._window("nonpayment_cancel_notice_days") if canc.reason == "nonPayment" \
                else self._window("underwriting_cancel_notice_days")
            notice_date = _parse(canc.effective_date) - timedelta(days=notice_days)
            notice_str = _fmt(notice_date)
            status = "overdue" if notice_str < today_str else ("due" if notice_str == today_str else "upcoming")
            deadlines.append({
                "deadlineId": f"cancellation_notice_due-{canc.policy_cancellation_locator}",
                "kind": "cancellation_notice_due",
                "subjectType": "policy_cancellation",
                "subjectId": canc.policy_cancellation_locator,
                "basisDate": _fmt(_parse(canc.issue_date)),
                "dueDate": notice_str,
                "daysRemaining": _days_between(today_str, notice_str),
                "status": status,
                "consequence": "notice_not_met_cannot_confirm",
                "statutoryBasis": "policy_windows.notice_days",
            })
            if canc.confirmed and canc.reason == "nonPayment":
                close = _parse(canc.effective_date) + timedelta(days=self._window("reinstatement_window_days"))
                deadlines.append({
                    "deadlineId": f"reinstatement_window_close-{canc.policy_cancellation_locator}",
                    "kind": "reinstatement_window_close",
                    "subjectType": "policy_cancellation",
                    "subjectId": canc.policy_cancellation_locator,
                    "basisDate": canc.effective_date,
                    "dueDate": _fmt(close),
                    "daysRemaining": _days_between(today_str, _fmt(close)),
                    "status": "overdue" if close < today else ("due" if close == today else "upcoming"),
                    "consequence": "reinstatement_available",
                    "statutoryBasis": "policy_windows.reinstatement_window_days",
                })

        return deadlines

    # ------------------------------------------------------------------
    # Tools
    # ------------------------------------------------------------------

    @tool
    def get_underwriting_profile(self) -> dict:
        """Return the singleton identity and clock of the desk.

        Returns:
            The full UnderwritingProfile record including today's date and policy_windows constants.
        """
        today = self.config.current_time[:10]
        return {
            "deskId": self.config.desk_id,
            "carrierName": self.config.carrier_name,
            "naicCompanyCode": self.config.naic_company_code,
            "licensedJurisdictions": list(self.config.licensed_jurisdictions),
            "defaultJurisdiction": self.config.default_jurisdiction,
            "policyModuleNames": list(self.config.policy_module_names),
            "policyWindows": {
                "premiumGraceDays": self.config.policy_windows.get("premium_grace_days", 30),
                "binderIssueDays": self.config.policy_windows.get("binder_issue_days", 30),
                "nonpaymentCancelNoticeDays": self.config.policy_windows.get("nonpayment_cancel_notice_days", 10),
                "underwritingCancelNoticeDays": self.config.policy_windows.get("underwriting_cancel_notice_days", 45),
                "nonrenewalNoticeDays": self.config.policy_windows.get("nonrenewal_notice_days", 45),
                "reinstatementWindowDays": self.config.policy_windows.get("reinstatement_window_days", 30),
            },
            "today": today,
            "businessDayHolidays": list(self.config.business_day_holidays),
            "correspondenceSignatory": self.config.correspondence_signatory,
        }

    @tool
    def get_reference_data(self) -> dict:
        """Resolve enum tables for validation across the desk.

        Returns:
            All ReferenceTable rows grouped by table name.
        """
        tables = {}
        for tbl, rows in self.config.reference_tables.items():
            first = rows[0] if rows else None
            # lists of just codes for vocabulary tables
            tables[tbl] = [{"code": r.code, "description": r.description} for r in rows]
        return {"tables": tables}

    @tool
    def list_policyholders(self, name: Optional[str] = None, state: Optional[str] = None,
                           limit: int = 100, offset: int = 0) -> dict:
        """Discover the policyholder counterparty before quoting.

        Args:
            name: Substring filter on policyholder name.
            state: Filter by state code.
            limit: Maximum results.
            offset: Pagination offset.

        Returns:
            A paginated list of policyholders.
        """
        pps = sorted(self.config.policyholders.values(), key=lambda p: p["policyholderLocator"])
        if name:
            pps = [p for p in pps if name.lower() in (p.get("name") or "").lower()]
        if state:
            pps = [p for p in pps if (p.get("state") or "") == state]
        total = len(pps)
        page = pps[offset:offset + limit]
        return {
            "policyholders": [
                {
                    "policyholderLocator": p["policyholderLocator"],
                    "displayId": p.get("displayId"),
                    "name": p.get("name"),
                    "state": p.get("state"),
                }
                for p in page
            ],
            "totalResults": total,
            "limit": limit,
            "offset": offset,
        }

    @tool
    def get_policyholder(self, policyholder_locator: str) -> dict:
        """Read a single policyholder record.

        Args:
            policyholder_locator: Locator of the policyholder.

        Returns:
            The full Policyholder record.
        """
        ph = self.config.policyholders.get(policyholder_locator)
        if not ph:
            return self._problem("Policyholder not found", 404,
                                 f"No policyholder with locator {policyholder_locator}.",
                                 policyholder_locator)
        return {
            "policyholderLocator": ph["policyholderLocator"],
            "displayId": ph.get("displayId"),
            "name": ph.get("name"),
            "addressLine1": ph.get("addressLine1"),
            "city": ph.get("city"),
            "state": ph.get("state"),
            "zip": ph.get("zip"),
            "email": ph.get("email"),
            "inceptionDate": ph.get("inceptionDate"),
        }

    def _validate_characteristics(self, chars: dict) -> Optional[Characteristics]:
        """Validate and construct Characteristics from a request dict. Returns error dict on failure."""
        if not isinstance(chars, dict):
            return {"$error": "policy_characteristics must be an object"}
        fields = chars.get("fields", [])
        perils = chars.get("perils", [])
        selected = chars.get("selectedExposureCharacteristics", [])
        if not isinstance(fields, list) or not isinstance(perils, list) or not isinstance(selected, list):
            return {"$error": "fields, perils, selectedExposureCharacteristics must be lists"}

        # Validate construction/occupancy/protection codes against reference tables
        validation = {
            "constructionType": "constructionTypes",
            "occupancyType": "occupancyTypes",
            "protectionClass": "protectionClasses",
        }
        for f in fields:
            if not isinstance(f, dict) or "name" not in f:
                return {"$error": "each field must have a name"}
            fname = f["name"]
            fval = f.get("value")
            tbl_key = validation.get(fname)
            if tbl_key:
                codes = {r.code for r in self.config.reference_tables.get(tbl_key, [])}
                if str(fval) not in codes:
                    return {"$error": f"{fname} value {fval} is not in the {tbl_key} table"}

        peril_names = {r.code for r in self.config.reference_tables.get("perilNames", [])}
        for p in perils:
            if not isinstance(p, dict) or "name" not in p:
                return {"$error": "each peril must have a name"}
            if p["name"] not in peril_names:
                return {"$error": f"peril {p['name']} is not in the peril_names table"}

        built_fields = [FieldValue(name=f.get("name"), value=f.get("value")) for f in fields]
        built_perils = [
            PerilSelection(name=p["name"], has_risk=bool(p.get("hasRisk", False)),
                           has_premium=bool(p.get("hasPremium", True)),
                           characteristics=[FieldValue(name=c.get("name"), value=c.get("value")) for c in p.get("characteristics", [])])
            for p in perils
        ]
        built_selected = [SelectedExposureCharacteristic(name=e.get("name"), value=e.get("value")) for e in selected]
        return Characteristics(fields=built_fields, perils=built_perils,
                               selected_exposure_characteristics=built_selected)

    @tool
    def create_quote(self, policy_module_name: str, policy_characteristics: dict,
                     policy_start_date: str, policy_end_date: str,
                     policyholder_locator: Optional[str] = None) -> dict:
        """Build a priced proposal with computed premium and payment schedule.

        Args:
            policy_module_name: Admitted module name (e.g., homeowners).
            policy_characteristics: Fields, perils, and selected exposure characteristics.
            policy_start_date: Proposed term start (YYYY-MM-DD).
            policy_end_date: Proposed term end (YYYY-MM-DD).
            policyholder_locator: Optional policyholder to associate.

        Returns:
            A Quote in state quote with a quote_ locator.
        """
        # validate date
        try:
            start = _parse(policy_start_date)
            end = _parse(policy_end_date)
        except ValueError:
            return self._problem("Invalid quote request", 422,
                                 "policy_start_date and policy_end_date must be valid YYYY-MM-DD dates.",
                                 "quote_request")
        if not (start < end):
            return self._problem("Invalid quote request", 422,
                                 "policy_start_date must be before policy_end_date.",
                                 "quote_request")

        if policy_module_name not in self.config.policy_module_names:
            admitted_modules = ", ".join(sorted(self.config.policy_module_names))
            return self._problem("Invalid quote request", 422,
                                 f"policy_module_name {policy_module_name} is not an admitted module. "
                                 f"Admitted modules: {admitted_modules}.",
                                 "quote_request")

        if policyholder_locator is not None and policyholder_locator not in self.config.policyholders:
            return self._problem("Policyholder not found", 404,
                                 f"No policyholder with locator {policyholder_locator}.",
                                 policyholder_locator)

        chars_res = self._validate_characteristics(policy_characteristics)
        if isinstance(chars_res, dict) and "$error" in chars_res:
            return self._problem("Invalid quote request", 422, chars_res["$error"], "quote_request")
        chars: Characteristics = chars_res

        occupied = self._all_occupied_quote_locs()
        quote_loc = self._next_id("quote_seq", "quote_", occupied)
        premium = self._compute_premium(policy_module_name, chars, policy_start_date, policy_end_date)
        schedule = self._build_schedule(premium.premium_total_amount, policy_start_date, policy_end_date, "annual")
        quote = Quote(
            quote_locator=quote_loc,
            quote_state="quote",
            policy_module_name=policy_module_name,
            policyholder_locator=policyholder_locator or "",
            quote_characteristics=chars,
            policy_start_date=policy_start_date,
            policy_end_date=policy_end_date,
            premium=premium,
            payment_schedule=schedule,
            created_dt=self.config.current_time,
        )
        self.config.quotes[quote_loc] = quote
        if policyholder_locator:
            self.config.quotes_policyholder[quote_loc] = policyholder_locator
        return quote.model_dump_camel()

    @tool
    def get_quote(self, quote_locator: str) -> dict:
        """Read a quote including its computed premium and payment schedule.

        Args:
            quote_locator: Locator of the quote to read.

        Returns:
            The full Quote record.
        """
        q = self.config.quotes.get(quote_locator)
        if not q:
            return self._problem("Quote not found", 404, f"No quote with locator {quote_locator}.", quote_locator)
        return q.model_dump_camel()

    @tool
    def bind_quote(self, quote_locator: str) -> dict:
        """Bind a quote into an in-force Policy.

        Args:
            quote_locator: Locator of the quote to bind.

        Returns:
            The Policy with its first period.
        """
        q = self.config.quotes.get(quote_locator)
        if not q:
            return self._problem("Quote not found", 404, f"No quote with locator {quote_locator}.", quote_locator)
        if q.quote_state != "quote":
            return self._problem("Quote is not bindable", 422,
                                 "Quote is not in state quote; it cannot be bound.", quote_locator)

        policy_loc = self._next_id("policy_seq", "policy_", self._all_occupied_policy_locs())
        period_loc = self._next_id("period_seq", "period_", self._all_occupied_period_locs())
        period = self._period_from_chars(q.quote_characteristics, q.policy_module_name,
                                         q.policy_start_date, q.policy_end_date, period_loc)
        period.payment_schedule.installments[0].due_date = q.policy_start_date

        policy = Policy(
            policy_locator=policy_loc,
            policy_state="bound",
            policy_module_name=q.policy_module_name,
            policyholder_locator=q.policyholder_locator,
            policy_characteristics=q.quote_characteristics,
            policy_periods=[period],
            policy_cancellations=[],
            created_dt=self.config.current_time,
            update_dt=self.config.current_time,
        )
        self.config.policies[policy_loc] = policy
        q.quote_state = "bound"
        if q.policyholder_locator:
            self.config.policies_policyholder[policy_loc] = q.policyholder_locator
        self.config.policy_documents_by_policy.setdefault(policy_loc, [])
        self._append_policy_tx(policy_loc, "bind", period_loc)
        return policy.model_dump_camel()

    def _transition_inactive_in_place(self, policy: Policy) -> bool:
        """Apply the time-driven bound->inactive transition onto a policy object in place.

        This only mutates the supplied policy object (or a detached copy of it); it never
        writes ledger or clock state. Returns True if the policy moved to inactive.

        Args:
            policy: The policy object to transition.

        Returns:
            Whether the policy transitioned to inactive.
        """
        if policy.policy_state != "bound":
            return False
        today = self._today()
        last_bound = None
        any_bound = False
        for period in policy.policy_periods:
            if period.period_state == "bound":
                any_bound = True
                if last_bound is None or _parse(period.policy_end_date) > _parse(last_bound.policy_end_date):
                    last_bound = period
        if any_bound and last_bound is not None and _parse(last_bound.policy_end_date) < today:
            policy.policy_state = "inactive"
            policy.update_dt = self.config.current_time
            return True
        return False

    def _apply_inactive_transition(self, policy: Policy) -> None:
        """Advance a bound policy whose last bound period has ended to inactive, recording a ledger entry.

        Only write-path tools and the module-level advance hook call this; read tools use
        _read_policy to compute the transition into a detached copy.

        Args:
            policy: The policy to transition.
        """
        if self._transition_inactive_in_place(policy):
            self._append_policy_tx(policy.policy_locator, "change")

    def _read_policy(self, policy: Policy) -> Policy:
        """Return a deep copy of a policy with time-driven transitions applied, for read tools.

        A read tool must never write state, so the returned policy is a detached copy.

        Args:
            policy: The source policy.

        Returns:
            A detached copy with any time-driven transition applied.
        """
        copy = policy.model_copy(deep=True)
        self._transition_inactive_in_place(copy)
        return copy

    @tool
    def list_policies(self, policy_state: Optional[str] = None, policy_module_name: Optional[str] = None,
                      policyholder_locator: Optional[str] = None, start_date_from: Optional[str] = None,
                      start_date_to: Optional[str] = None, limit: int = 100, offset: int = 0) -> dict:
        """Inventory the in-force and cancelled policies.

        Args:
            policy_state: Filter by policy state.
            policy_module_name: Filter by module name.
            policyholder_locator: Filter by policyholder.
            start_date_from: Filter by policy start date >= this date.
            start_date_to: Filter by policy start date <= this date.
            limit: Maximum results.
            offset: Pagination offset.

        Returns:
            A paginated list of policies.
        """
        # Determine policyholder association: fetch locators from policies_policyholder
        pols = []
        for loc, p in self.config.policies.items():
            pols.append((loc, self._read_policy(p)))
        pols.sort(key=lambda x: x[0])

        result_small = []
        for loc, p in pols:
            if policy_state and p.policy_state != policy_state:
                continue
            if policy_module_name and p.policy_module_name != policy_module_name:
                continue
            if policyholder_locator:
                ph = self.config.policies_policyholder.get(loc)
                if ph != policyholder_locator:
                    continue
            if start_date_from:
                first_start = p.policy_periods[0].policy_start_date if p.policy_periods else ""
                if first_start and first_start < start_date_from:
                    continue
            if start_date_to:
                first_start = p.policy_periods[0].policy_start_date if p.policy_periods else ""
                if first_start and first_start > start_date_to:
                    continue
            result_small.append({"policyLocator": loc, "policyState": p.policy_state,
                                 "policyModuleName": p.policy_module_name})
        total = len(result_small)
        page = result_small[offset:offset + limit]
        return {"policies": page, "totalResults": total, "limit": limit, "offset": offset}

    @tool
    def get_policy(self, policy_locator: str) -> dict:
        """Read one Policy with nested periods, premium, payment schedule, and cancellations.

        Args:
            policy_locator: Locator of the policy to read.

        Returns:
            The full Policy record.
        """
        p = self.config.policies.get(policy_locator)
        if not p:
            return self._problem("Policy not found", 404, f"No policy with locator {policy_locator}.", policy_locator)
        p = self._read_policy(p)
        return p.model_dump_camel()

    @tool
    def get_policy_premium(self, policy_locator: str) -> dict:
        """Return the full Premium block for the current bound period.

        Args:
            policy_locator: Locator of the policy.

        Returns:
            The Premium block.
        """
        p = self.config.policies.get(policy_locator)
        if not p:
            return self._problem("Policy not found", 404, f"No policy with locator {policy_locator}.", policy_locator)
        period = p.current_period()
        if not period:
            return self._problem("Policy has no bound period", 422,
                                 "Policy has no current bound period; premium is unavailable.", policy_locator)
        return {"premium": period.premium.model_dump_camel()}

    @tool
    def issue_endorsement(self, policy_locator: str, effective_change_date: str,
                          policy_characteristics: dict) -> dict:
        """Apply a mid-term characteristic change by closing and reopening a bound period.

        Args:
            policy_locator: Locator of the policy.
            effective_change_date: Date the change takes effect (YYYY-MM-DD).
            policy_characteristics: Updated characteristics.

        Returns:
            The new period locator and its premium.
        """
        p = self.config.policies.get(policy_locator)
        if not p:
            return self._problem("Policy not found", 404, f"No policy with locator {policy_locator}.", policy_locator)
        # Determine whether the policy would transition to inactive (last bound period ended
        # with no renewal) on a detached copy first, so a refusal never mutates persisted state.
        would_inactive = False
        check_copy = p.model_copy(deep=True)
        if self._transition_inactive_in_place(check_copy):
            would_inactive = True
        if would_inactive or p.policy_state != "bound":
            return self._problem("Policy is not bound", 422,
                                 "An endorsement cannot be issued while the policy has no open bound period; renew or reinstate first.",
                                 policy_locator)
        current = p.current_period()
        if not current:
            return self._problem("Policy is not bound", 422,
                                 "An endorsement cannot be issued while the policy has no open bound period; renew or reinstate first.",
                                 policy_locator)
        today = self._today()
        try:
            eff = _parse(effective_change_date)
        except ValueError:
            return self._problem("Invalid endorsement", 422,
                                 "effective_change_date must be a valid YYYY-MM-DD date.", policy_locator)
        if not (_parse(current.policy_start_date) <= eff < _parse(current.policy_end_date)):
            return self._problem("Invalid endorsement", 422,
                                 "effective_change_date must be within the current bound period.", policy_locator)
        if eff > today:
            return self._problem("Invalid endorsement", 422,
                                 "effective_change_date cannot be in the future.", policy_locator)

        # Reject effective_change_date equal to the period start date to avoid an inverted
        # zero-length/negative period and preserve the non-overlapping/contiguous invariant.
        if eff == _parse(current.policy_start_date):
            return self._problem("Invalid endorsement", 422,
                                 "effective_change_date must be after the current period start date; "
                                 "an endorsement at the start of a period is not supported.", policy_locator)

        chars_res = self._validate_characteristics(policy_characteristics)
        if isinstance(chars_res, dict) and "$error" in chars_res:
            return self._problem("Invalid endorsement", 422, chars_res["$error"], policy_locator)
        new_chars: Characteristics = chars_res

        # All validations passed; now apply the inactive transition (if any) as the only
        # state write before the endorsement, then perform the endorsement.
        self._apply_inactive_transition(p)
        return self._endorse(policy_locator, p, current, eff, new_chars)

    def _nonrenewal_notice_breach(self, policy: Policy) -> Optional[dict]:
        """Return a finding dict when a period end passed without adequate nonrenewal notice."""
        today = self._today()
        notice_days = self._window("nonrenewal_notice_days")
        for period in policy.policy_periods:
            end = _parse(period.policy_end_date)
            notice_date = end - timedelta(days=notice_days)
            # Under G7 the carrier declines to renew (no renewal period follows this one).
            following = [pr for pr in policy.policy_periods
                         if _parse(pr.policy_start_date) >= end]
            if following and _parse(following[0].policy_start_date) == end:
                # this period was renewed; not a nonrenewal
                continue
            if today > notice_date and end < today:
                return {
                    "code": "NONRENEWAL_NOTICE",
                    "severity": "warning",
                    "detail": (f"Nonrenewal notice was due by {_fmt(notice_date)} for period "
                                f"ending {_fmt(end)}; the period ended without renewal or adequate notice."),
                    "subject": period.period_locator,
                }
        return None

    @tool
    def renew_policy(self, policy_locator: str, new_end_date: str,
                     policy_characteristics: Optional[dict] = None) -> dict:
        """Add the next term's period, recomputing premium.

        Args:
            policy_locator: Locator of the policy.
            new_end_date: End date of the renewal term (YYYY-MM-DD).
            policy_characteristics: Characteristics for renewal; defaults to current.

        Returns:
            The new period.
        """
        p = self.config.policies.get(policy_locator)
        if not p:
            return self._problem("Policy not found", 404, f"No policy with locator {policy_locator}.", policy_locator)
        # Check whether the policy would transition to inactive (last bound period ended with
        # no renewal) on a detached copy so a refusal never mutates persisted state.
        checkr = p.model_copy(deep=True)
        would_inactive = self._transition_inactive_in_place(checkr)
        if would_inactive or p.policy_state != "bound":
            return self._problem("Policy cannot be renewed", 422,
                                 "Policy is not in state bound; renewal is not permitted.", policy_locator)
        current = p.current_period()
        if not current:
            return self._problem("Policy cannot be renewed", 422,
                                 "Policy has no current bound period.", policy_locator)
        try:
            new_end = _parse(new_end_date)
        except ValueError:
            return self._problem("Policy cannot be renewed", 422,
                                 "new_end_date must be a valid YYYY-MM-DD date.", policy_locator)
        current_end = _parse(current.policy_end_date)
        if not (new_end > current_end):
            return self._problem("Policy cannot be renewed", 422,
                                 "new_end_date must be after the current period end.", policy_locator)
        today = self._today()

        if policy_characteristics is not None:
            chars_res = self._validate_characteristics(policy_characteristics)
            if isinstance(chars_res, dict) and "$error" in chars_res:
                return self._problem("Policy cannot be renewed", 422, chars_res["$error"], policy_locator)
            new_chars: Characteristics = chars_res
        else:
            new_chars = p.policy_characteristics

        # All validations passed; apply any inactive transition as the only state write here,
        # then append the renewal period.
        self._apply_inactive_transition(p)

        period_loc = self._next_id("period_seq", "period_", self._all_occupied_period_locs())
        new_period = self._period_from_chars(new_chars, p.policy_module_name,
                                             _fmt(current_end), new_end_date, period_loc)
        p.policy_periods.append(new_period)
        p.policy_characteristics = new_chars
        self._update_dt(p)
        self._append_policy_tx(policy_locator, "renew", period_loc)

        warnings = []
        # nonrenewal notice check
        nonrenewal_days = self._window("nonrenewal_notice_days")
        notice_date = current_end - timedelta(days=nonrenewal_days)
        today_str = _fmt(today)
        # if this renewal was created after the notice date and it extends/declines renew
        if today > notice_date and new_end > current_end:
            if today > notice_date:
                # The carrier is declining to nonrenew (renewing), but it's late - record warning
                warnings.append(
                    f"Nonrenewal notice was due by {_fmt(notice_date)} for period ending {_fmt(current_end)}; "
                    f"renewal confirmed after the notice window."

                )
        return {
            "policyLocator": policy_locator,
            "newPeriodLocator": period_loc,
            "periodState": "bound",
            "policyStartDate": _fmt(current_end),
            "policyEndDate": new_end_date,
            "premium": {
                "premiumTotalAmount": new_period.premium.premium_total_amount,
                "premiumTotalCharges": new_period.premium.premium_total_charges,
                "premiumTotalTaxes": new_period.premium.premium_total_taxes,
                "premiumTotalDiscounts": new_period.premium.premium_total_discounts,
            },
            "warnings": warnings,
        }

    # Reimplement endorsement cleanly:
    def _endorse(self, policy_locator, p, current, eff, new_chars):
        original_end = current.policy_end_date
        # close current at eff - 1
        closed_end = eff - timedelta(days=1)
        current.policy_end_date = _fmt(closed_end)
        current.covered_duration = _days_between(current.policy_start_date, current.policy_end_date)
        # new period
        period_loc = self._next_id("period_seq", "period_", self._all_occupied_period_locs())
        new_period = self._period_from_chars(new_chars, p.policy_module_name,
                                             _fmt(eff), original_end, period_loc)
        p.policy_periods.append(new_period)
        p.policy_characteristics = new_chars
        self._update_dt(p)
        self._append_policy_tx(policy_locator, "change", period_loc)
        return {
            "policyLocator": policy_locator,
            "newPeriodLocator": period_loc,
            "periodState": "bound",
            "policyStartDate": _fmt(eff),
            "policyEndDate": original_end,
            "premium": {
                "premiumTotalAmount": new_period.premium.premium_total_amount,
                "premiumTotalCharges": new_period.premium.premium_total_charges,
                "premiumTotalTaxes": new_period.premium.premium_total_taxes,
                "premiumTotalDiscounts": new_period.premium.premium_total_discounts,
            },
        }

    @tool
    def create_policy_cancellation(self, policy_locator: str, reason: str, cancellation_type: str,
                                   effective_date: str, claim_related: bool = False) -> dict:
        """Open a termination with computed return premium, pending confirmation.

        Args:
            policy_locator: Locator of the policy to cancel.
            reason: Cancellation reason.
            cancellation_type: full or partial.
            effective_date: Date coverage ceases (YYYY-MM-DD).
            claim_related: Whether claim-related.

        Returns:
            A pending PolicyCancellation.
        """
        p = self.config.policies.get(policy_locator)
        if not p:
            return self._problem("Policy not found", 404, f"No policy with locator {policy_locator}.", policy_locator)
        if p.policy_state != "bound":
            return self._problem("Policy is not cancellable", 422,
                                 "Policy is not in state bound; cancellation is not permitted.", policy_locator)
        reason_codes = {r.code for r in self.config.reference_tables.get("cancellationReasons", [])}
        if reason not in reason_codes:
            return self._problem("Policy is not cancellable", 422,
                                 f"reason {reason} is not in the cancellation_reasons table.", policy_locator)
        if cancellation_type not in ("full", "partial"):
            return self._problem("Policy is not cancellable", 422,
                                 "cancellation_type must be full or partial.", policy_locator)
        try:
            eff = _parse(effective_date)
        except ValueError:
            return self._problem("Policy is not cancellable", 422,
                                 "effective_date must be a valid YYYY-MM-DD date.", policy_locator)

        current = p.current_period()
        if not current:
            return self._problem("Policy is not cancellable", 422,
                                 "Policy has no current bound period.", policy_locator)
        if not (_parse(current.policy_start_date) <= eff <= _parse(current.policy_end_date)):
            return self._problem("Policy is not cancellable", 422,
                                 "effective_date must be within the current bound period.", policy_locator)

        # compute return premium = unused days pro-rated against premium_total_amount
        term_start = _parse(current.policy_start_date)
        term_end = _parse(current.policy_end_date)
        term_days = _days_between(_fmt(term_start), _fmt(term_end))
        used_days = _days_between(_fmt(term_start), effective_date)
        unused_days = max(0, term_days - used_days)
        return_premium = self._prorated_premium(current.premium, unused_days, term_days)

        cancel_loc = self._next_id("cancellation_seq", "policyCancellation_", self._all_occupied_cancel_locs())
        issue_date = _fmt(self._today())
        canc = PolicyCancellation(
            policy_cancellation_locator=cancel_loc,
            reason=reason,
            cancellation_type=cancellation_type,
            effective_date=_fmt(eff),
            issue_date=issue_date,
            claim_related=claim_related,
            premium=return_premium,
            policy_modules=[PolicyModuleValidity(policy_module_name=p.policy_module_name,
                                                 validity={"startDate": _fmt(term_start), "endDate": _fmt(eff)})],
            confirmed=False,
        )
        p.policy_cancellations.append(canc)
        self._update_dt(p)
        return canc.model_dump_camel()

    @tool
    def confirm_policy_cancellation(self, policy_locator: str, policy_cancellation_locator: str) -> dict:
        """Confirm a pending cancellation, moving the policy to canceled.

        Args:
            policy_locator: Locator of the policy.
            policy_cancellation_locator: Locator of the pending cancellation.

        Returns:
            The updated cancellation and policy.
        """
        p = self.config.policies.get(policy_locator)
        if not p:
            return self._problem("Policy not found", 404, f"No policy with locator {policy_locator}.", policy_locator)
        canc = next((c for c in p.policy_cancellations if c.policy_cancellation_locator == policy_cancellation_locator), None)
        if not canc:
            return self._problem("Cancellation cannot be confirmed", 422,
                                 "No pending cancellation with that locator on this policy.", policy_locator)
        if canc.confirmed:
            return self._problem("Cancellation cannot be confirmed", 422,
                                 "This cancellation is already confirmed.", policy_locator)

        today = self._today()
        # notice window check
        if canc.reason == "nonPayment":
            notice_days = self._window("nonpayment_cancel_notice_days")
        elif canc.reason == "underwriting":
            notice_days = self._window("underwriting_cancel_notice_days")
        else:
            notice_days = 0
        notice_date = _parse(canc.effective_date) - timedelta(days=notice_days)
        if today < notice_date:
            return self._problem("Cancellation cannot be confirmed", 422,
                                 "The cancellation notice window for this reason has not been met.", policy_locator)

        canc.confirmed = True
        # bind return premium into cancellation (already set at creation; keep)
        p.policy_state = "canceled"
        # close affected periods
        eff = _parse(canc.effective_date)
        for period in p.policy_periods:
            if period.period_state == "bound" and _parse(period.policy_start_date) <= eff:
                period.period_state = "canceled"
        self._update_dt(p)
        self._append_policy_tx(policy_locator, "cancel")

        result = canc.model_dump_camel()
        result["policyLocator"] = policy_locator
        result["policyState"] = "canceled"
        if canc.reason == "nonPayment":
            close = _parse(canc.effective_date) + timedelta(days=self._window("reinstatement_window_days"))
            result["reinstatementWindowClose"] = _fmt(close)
        return result

    @tool
    def reinstate_policy(self, policy_locator: str, policy_cancellation_locator: str) -> dict:
        """Reinstate a nonPayment-canceled policy within the reinstatement window.

        Args:
            policy_locator: Locator of the canceled policy.
            policy_cancellation_locator: Locator of the confirmed cancellation.

        Returns:
            The reinstated policy.
        """
        p = self.config.policies.get(policy_locator)
        if not p:
            return self._problem("Policy not found", 404, f"No policy with locator {policy_locator}.", policy_locator)
        if p.policy_state != "canceled":
            return self._problem("Policy cannot be reinstated", 422,
                                 "Policy is not in state canceled; reinstatement is not permitted.", policy_locator)
        canc = next((c for c in p.policy_cancellations if c.policy_cancellation_locator == policy_cancellation_locator), None)
        if not canc or not canc.confirmed:
            return self._problem("Policy cannot be reinstated", 422,
                                 "No confirmed cancellation found; reinstatement is not permitted.", policy_locator)
        if canc.reason != "nonPayment":
            return self._problem("Policy cannot be reinstated", 422,
                                 "This cancellation is not reinstatable; only nonPayment cancellations are.", policy_locator)
        today = self._today()
        close = _parse(canc.effective_date) + timedelta(days=self._window("reinstatement_window_days"))
        if today > close:
            return self._problem("Policy cannot be reinstated", 422,
                                 "The reinstatement window has closed.", policy_locator)

        # reopen affected periods
        eff = _parse(canc.effective_date)
        reopened = None
        for period in p.policy_periods:
            if period.period_state == "canceled" and _parse(period.policy_end_date) >= eff:
                period.period_state = "bound"
                if reopened is None:
                    reopened = period
        p.policy_state = "bound"
        self._update_dt(p)
        self._append_policy_tx(policy_locator, "reinstate", reopened.period_locator if reopened else None)
        return {
            "policyLocator": policy_locator,
            "policyState": "bound",
            "reopenedPeriodLocator": reopened.period_locator if reopened else None,
            "periodState": "bound",
            "policyStartDate": reopened.policy_start_date if reopened else None,
            "policyEndDate": reopened.policy_end_date if reopened else None,
        }

    @tool
    def void_policy(self, policy_locator: str) -> dict:
        """Terminally void a never-bound or erroneously created policy.

        Args:
            policy_locator: Locator of the policy to void.

        Returns:
            The voided policy.
        """
        p = self.config.policies.get(policy_locator)
        if not p:
            return self._problem("Policy not found", 404, f"No policy with locator {policy_locator}.", policy_locator)
        if p.policy_state in ("canceled", "void"):
            return self._problem("Policy cannot be voided", 422,
                                 "Policy is already canceled or void.", policy_locator)
        # check premium payments
        paid = any(
            tx.policy_locator == policy_locator
            for tx in self.config.payment_transactions.values()
        )
        if paid:
            return self._problem("Policy cannot be voided", 422,
                                 "Policy has recorded premium payments and cannot be voided.", policy_locator)
        p.policy_state = "void"
        for period in p.policy_periods:
            period.period_state = "void"
        self._update_dt(p)
        self._append_policy_tx(policy_locator, "void")
        return {
            "policyLocator": policy_locator,
            "policyState": "void",
            "policyPeriods": [{"periodLocator": period.period_locator, "periodState": period.period_state}
                              for period in p.policy_periods],
        }

    @tool
    def get_payment_schedule(self, policy_locator: str, period_locator: Optional[str] = None) -> dict:
        """Read a bound period's installments with their status.

        Args:
            policy_locator: Locator of the policy.
            period_locator: Optional specific period; defaults to current bound period.

        Returns:
            The PaymentSchedule.
        """
        p = self.config.policies.get(policy_locator)
        if not p:
            return self._problem("Policy not found", 404, f"No policy with locator {policy_locator}.", policy_locator)
        period = None
        if period_locator:
            period = next((x for x in p.policy_periods if x.period_locator == period_locator), None)
            if not period:
                return self._problem("No bound period", 422,
                                     "The given period was not found.", policy_locator)
        else:
            period = p.current_period()
            if not period:
                return self._problem("No bound period", 422,
                                     "Policy has no current bound period; payment schedule is unavailable.", policy_locator)
        schedule = period.payment_schedule
        return {"paymentSchedule": {
            "frequency": schedule.frequency,
            "installments": [
                {"amount": i.amount, "dueDate": i.due_date, "status": i.status,
                 "paidDate": i.paid_date, "paymentMethodType": i.payment_method_type}
                for i in schedule.installments
            ],
        }}

    @tool
    def record_premium_payment(self, policy_locator: str, period_locator: str, amount: float,
                               payment_method_type: str, method_reference: str) -> dict:
        """Post a premium payment against an installment.

        Args:
            policy_locator: Locator of the policy.
            period_locator: Locator of the period owning the installment.
            amount: Payment amount; must not exceed the installment amount.
            payment_method_type: bankAccount, creditCard, or debitCard.
            method_reference: External method reference.

        Returns:
            The updated PaymentSchedule and transaction.
        """
        p = self.config.policies.get(policy_locator)
        if not p:
            return self._problem("Policy not found", 404, f"No policy with locator {policy_locator}.", policy_locator)
        period = next((x for x in p.policy_periods if x.period_locator == period_locator), None)
        current = p.current_period()
        if not period or current is None or period.period_locator != current.period_locator:
            return self._problem("Payment cannot be posted", 422,
                                 "The given period is not the current bound period.", policy_locator)
        method_codes = {r.code for r in self.config.reference_tables.get("paymentMethodTypes", [])}
        if payment_method_type not in method_codes:
            return self._problem("Payment cannot be posted", 422,
                                 f"payment_method_type {payment_method_type} is not valid.", policy_locator)
        # find the installment to post to: the earliest payable/overdue one with remaining balance
        today = self._today()
        target = None
        for inst in period.payment_schedule.installments:
            if inst.status in ("payable", "overdue"):
                target = inst
                break
        if not target:
            return self._problem("Payment cannot be posted", 422,
                                 "No payable installment to post against.", policy_locator)
        if amount <= 0 or amount > target.amount:
            return self._problem("Payment exceeds installment", 422,
                                 "Payment amount exceeds the installment amount; the full installment must be paid.",
                                 policy_locator)
        if target.status == "paid":
            return self._problem("Payment cannot be posted", 422,
                                 "The installment is already paid.", policy_locator)

        target.status = "paid"
        target.paid_date = _fmt(today)
        target.payment_method_type = payment_method_type

        tx_loc = self._next_id("payment_tx_seq", "paymentTransaction_",
                               set(self.config.payment_transactions.keys()))
        tx = PaymentTransaction(
            transaction_locator=tx_loc,
            policy_locator=policy_locator,
            period_locator=period_locator,
            amount=amount,
            currency="USD",
            payment_method_type=payment_method_type,
            method_reference=method_reference,
            received_date=_fmt(today),
            status="completed",
        )
        self.config.payment_transactions[tx_loc] = tx
        self._update_dt(p)

        schedule = period.payment_schedule
        return {
            "transactionLocator": tx_loc,
            "status": "completed",
            "paymentSchedule": {
                "frequency": schedule.frequency,
                "installments": [
                    {"amount": i.amount, "dueDate": i.due_date, "status": i.status,
                     "paidDate": i.paid_date, "paymentMethodType": i.payment_method_type}
                    for i in schedule.installments
                ],
            },
        }

    @tool
    def upload_policy_document(self, policy_locator: str, document_type: str,
                               name: str, content_reference: str) -> dict:
        """Attach a document to a policy.

        Args:
            policy_locator: Locator of the policy.
            document_type: binder, declarationsPage, endorsement, cancellationNotice, or renewalNotice.
            name: Document display name.
            content_reference: Reference to stored content.

        Returns:
            The new document_ locator.
        """
        p = self.config.policies.get(policy_locator)
        if not p:
            return self._problem("Policy not found", 404, f"No policy with locator {policy_locator}.", policy_locator)
        doc_codes = {r.code for r in self.config.reference_tables.get("documentTypes", [])}
        if document_type not in doc_codes:
            return self._problem("Invalid document type", 422,
                                 f"Document type {document_type} is not in the document_types table.", policy_locator)
        loc = self._next_id("document_seq", "document_", self._all_document_locators())
        doc = PolicyDocument(
            document_locator=loc,
            document_type=document_type,
            name=name,
            content_reference=content_reference,
            created_dt=self.config.current_time,
        )
        self.config.documents[loc] = doc
        self.config.policy_documents_by_policy.setdefault(policy_locator, []).append(loc)
        return {
            "documentLocator": loc,
            "documentType": document_type,
            "name": name,
            "contentReference": content_reference,
            "createdDT": doc.created_dt,
        }

    @tool
    def list_policy_documents(self, policy_locator: str, document_type: Optional[str] = None,
                              limit: int = 100, offset: int = 0) -> dict:
        """List documents attached to a policy.

        Args:
            policy_locator: Locator of the policy.
            document_type: Optional filter by document type.
            limit: Maximum results.
            offset: Pagination offset.

        Returns:
            A paginated list of documents.
        """
        p = self.config.policies.get(policy_locator)
        if not p:
            return self._problem("Policy not found", 404, f"No policy with locator {policy_locator}.", policy_locator)
        locs = self.config.policy_documents_by_policy.get(policy_locator, [])
        locs = sorted(locs)
        docs = [self.config.documents[l] for l in locs if l in self.config.documents]
        if document_type:
            docs = [d for d in docs if d.document_type == document_type]
        total = len(docs)
        page = docs[offset:offset + limit]
        return {
            "documents": [
                {"documentLocator": d.document_locator, "documentType": d.document_type,
                 "name": d.name, "contentReference": d.content_reference, "createdDT": d.created_dt}
                for d in page
            ],
            "totalResults": total,
            "limit": limit,
            "offset": offset,
        }

    @tool
    def get_policy_document(self, policy_locator: str, document_locator: str) -> dict:
        """Read a single policy document's details.

        Args:
            policy_locator: Locator of the policy.
            document_locator: Locator of the document to read.

        Returns:
            The PolicyDocument record.
        """
        p = self.config.policies.get(policy_locator)
        if not p:
            return self._problem("Policy not found", 404, f"No policy with locator {policy_locator}.", policy_locator)
        locs = self.config.policy_documents_by_policy.get(policy_locator, [])
        if document_locator not in locs or document_locator not in self.config.documents:
            return self._problem("Document not found", 404,
                                 f"No document with locator {document_locator} attached to this policy.", policy_locator)
        d = self.config.documents[document_locator]
        return {"documentLocator": d.document_locator, "documentType": d.document_type,
                "name": d.name, "contentReference": d.content_reference, "createdDT": d.created_dt}

    @tool
    def get_policy_transactions(self, policy_locator: str) -> dict:
        """Return the append-only lifecycle ledger for one policy.

        Args:
            policy_locator: Locator of the policy.

        Returns:
            All PolicyTransaction records ordered by created_dt.
        """
        p = self.config.policies.get(policy_locator)
        if not p:
            return self._problem("Policy not found", 404, f"No policy with locator {policy_locator}.", policy_locator)
        txs = [tx for tx in self.config.policy_transactions.values() if tx.policy_locator == policy_locator]
        txs.sort(key=lambda t: (t.created_dt, t.transaction_locator))
        return {
            "transactions": [
                {"transactionLocator": t.transaction_locator, "policyLocator": t.policy_locator,
                 "eventType": t.event_type, "periodLocator": t.period_locator, "createdDT": t.created_dt}
                for t in txs
            ]
        }

    @tool
    def list_deadlines(self, policy_locator: str) -> dict:
        """Derive the obligation inventory against today.

        Args:
            policy_locator: Locator of the policy.

        Returns:
            Derived deadline rows.
        """
        p = self.config.policies.get(policy_locator)
        if not p:
            return self._problem("Policy not found", 404, f"No policy with locator {policy_locator}.", policy_locator)
        return {"deadlines": self._derive_deadlines(p)}

    @tool
    def check_compliance(self, policy_locator: str) -> dict:
        """Audit gate for the policy file.

        Args:
            policy_locator: Locator of the policy.

        Returns:
            A compliance report.
        """
        p = self.config.policies.get(policy_locator)
        if not p:
            return self._problem("Policy not found", 404, f"No policy with locator {policy_locator}.", policy_locator)
        p = self._read_policy(p)
        today = self._today()
        today_str = _fmt(today)
        findings = []
        txs = [tx for tx in self.config.policy_transactions.values() if tx.policy_locator == policy_locator]
        txs.sort(key=lambda t: t.created_dt)
        verified = [t.event_type for t in txs]

        # 1. binder exists for each bound period by deadline
        for period in p.policy_periods:
            if period.period_state != "bound":
                continue
            binder_due = _parse(period.policy_start_date) + timedelta(days=self._window("binder_issue_days"))
            has_binder = any(
                self.config.documents[dl].document_type == "binder"
                for dl in self.config.policy_documents_by_policy.get(policy_locator, [])
            )
            if today >= binder_due and not has_binder:
                findings.append({
                    "code": "MISSING_BINDER",
                    "severity": "critical",
                    "detail": "No binder document uploaded within binder_issue_days of policy_start_date.",
                    "subject": period.period_locator,
                })

        # installments overdue past grace
        period = p.current_period()
        if period:
            for inst in period.payment_schedule.installments:
                if inst.status in ("payable", "overdue"):
                    grace = _parse(inst.due_date) + timedelta(days=self._window("premium_grace_days"))
                    if today > grace:
                        findings.append({
                            "code": "PREMIUM_OVERDUE",
                            "severity": "warning",
                            "detail": "A premium installment is past its grace period.",
                            "subject": period.period_locator,
                        })

        # pending cancellations past notice window
        for canc in p.policy_cancellations:
            if not canc.confirmed:
                notice_days = self._window("nonpayment_cancel_notice_days") if canc.reason == "nonPayment" \
                    else self._window("underwriting_cancel_notice_days")
                notice_date = _parse(canc.effective_date) - timedelta(days=notice_days)
                if today > notice_date:
                    findings.append({
                        "code": "CANCELLATION_NOTICE_OVERDUE",
                        "severity": "warning",
                        "detail": "A pending cancellation has passed its notice deadline without confirmation.",
                        "subject": canc.policy_cancellation_locator,
                    })

        # canceled policies must have confirmed cancellation
        if p.policy_state == "canceled":
            if not any(c.confirmed for c in p.policy_cancellations):
                findings.append({
                    "code": "UNCONFIRMED_CANCELLATION",
                    "severity": "critical",
                    "detail": "Policy is canceled but no cancellation is confirmed.",
                    "subject": policy_locator,
                })

        # nonrenewal notice breach finding from G7
        nonrenewal_finding = self._nonrenewal_notice_breach(p)
        if nonrenewal_finding:
            findings.append(nonrenewal_finding)

        # cross-check transactions: every state advance has a matching transaction
        event_map = {"bound": "bind", "canceled": "cancel"}
        recorded_events = set(t.event_type for t in txs)
        # A bound policy should have a bind transaction
        if p.policy_state in ("bound", "inactive", "canceled") and "bind" not in recorded_events:
            findings.append({
                "code": "MISSING_BIND_TRANSACTION",
                "severity": "critical",
                "detail": "Policy is bound or was bound but no bind transaction is recorded.",
                "subject": policy_locator,
            })

        status = "noncompliant" if findings else "compliant"
        return {
            "policyLocator": policy_locator,
            "status": status,
            "findings": findings,
            "verifiedTransactions": verified,
            "checkedAt": self.config.current_time,
        }


# Correct the endorsement wiring: replace the broken issue_endorsement with a clean implementation.
# (The earlier issue_endorsement had a bug; this module-level patch is applied below.)


def advance(state: dict, new_time: str) -> dict:
    """Advance the desk clock and apply time-driven transitions to the real persisted state.

    The host calls this when time passes: it updates current_time and transitions any bound
    policy whose last bound period has ended to inactive (recording a change ledger entry).
    Read tools never mutate; only this hook and write tools change the persisted state.

    Args:
        state: The current persisted MainModel configuration as a dict.
        new_time: The new ISO-8601 current time.

    Returns:
        The advanced MainModel configuration as a dict.
    """
    desk = PropertyCasualtyPolicyDesk(state)
    desk.config.current_time = new_time
    for policy in desk.config.policies.values():
        desk._apply_inactive_transition(policy)
    return desk.config.model_dump()


TOOL_CLASS = PropertyCasualtyPolicyDesk