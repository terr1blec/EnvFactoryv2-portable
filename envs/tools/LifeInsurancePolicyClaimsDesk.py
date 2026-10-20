from pydantic import BaseModel, Field, field_validator
from typing import Dict, List, Optional, Literal

from src.utils.decorator import tool

# ---------------------------------------------------------------------------
# Database Schema
# ---------------------------------------------------------------------------

class CarrierPolicyWindows(BaseModel):
    """Statutory windows controlling every dated obligation on the desk."""
    free_look_days: int = Field(default=20, ge=0, description="Free-look right window in days.")
    grace_days: int = Field(default=31, ge=0, description="Premium grace period in days.")
    lapse_reinstatement_months: int = Field(default=36, ge=0, description="Reinstatement window in months after lapse.")
    incontestability_months: int = Field(default=24, ge=0, description="Contestability period in months from issue.")
    suicide_exclusion_months: int = Field(default=24, ge=0, description="Suicide exclusion period in months from issue.")
    surrender_charge_months: int = Field(default=24, ge=0, description="Period during which a surrender charge applies.")
    premium_loan_grace_days: int = Field(default=61, ge=0, description="Grace for premium loans.")
    claim_acknowledge_days: int = Field(default=15, ge=0, description="Days to acknowledge a claim.")
    claim_investigation_days: int = Field(default=45, ge=0, description="Days to complete claim investigation.")
    claim_payment_days: int = Field(default=30, ge=0, description="Days to pay an approved claim.")
    death_benefit_interest_rate: float = Field(default=0.04, ge=0, description="Statutory interest on death benefits.")
    escheat_after_months: int = Field(default=60, ge=0, description="Dormancy before unclaimed benefits escheat.")

class CarrierProfile(BaseModel):
    """Singleton root config and the desk clock."""
    carrier_id: str = Field(default="CAR-0001", description="Unique carrier identifier.")
    carrier_name: str = Field(default="Atlas Life & Annuity", description="Carrier legal name.")
    naic_company_code: str = Field(default="76123", description="NAIC company code.")
    domicile_jurisdiction: str = Field(default="NY", description="State of domicile.")
    policy_windows: CarrierPolicyWindows = Field(default_factory=CarrierPolicyWindows, description="Statutory windows.")
    business_day_holidays: List[str] = Field(default=["2027-01-01", "2027-12-25"], description="Holiday ISO dates.")

class Customer(BaseModel):
    """Counterparty master; owner, insured, and beneficiaries resolve here."""
    customer_id: str = Field(..., description="Unique customer identifier.")
    customer_name: str = Field(..., description="Name of the customer.")
    customer_type: Literal["individual", "trust", "estate", "charity"] = Field(..., description="Customer type.")
    ssn_masked: str = Field(default="", description="Masked SSN.")
    dob: str = Field(default="", description="Date of birth.")
    address: str = Field(default="", description="Street address.")
    email: str = Field(default="", description="Email address.")
    phone: str = Field(default="", description="Phone number.")
    status: Literal["active", "deceased", "quarantined"] = Field(default="active", description="Customer status.")
    created_at: str = Field(default="", description="Creation timestamp.")
    updated_at: str = Field(default="", description="Last update timestamp.")

class Beneficiary(BaseModel):
    """Designated recipient of the death benefit."""
    beneficiary_id: str = Field(..., description="Unique beneficiary identifier.")
    policy_number: str = Field(..., description="Owning policy number.")
    customer_id: str = Field(..., description="Customer id the beneficiary resolves to.")
    name: str = Field(..., description="Beneficiary display name.")
    relationship: Literal["spouse", "child", "parent", "sibling", "trust", "estate", "charity", "other"] = Field(..., description="Relationship.")
    share_pct: int = Field(..., ge=0, le=100, description="Percentage share of benefit.")
    basis: Literal["primary", "contingent"] = Field(..., description="Primary or contingent.")
    status: Literal["active", "lapsed_due_to_predate", "paid"] = Field(default="active", description="Beneficiary status.")
    last_known_contact: str = Field(default="", description="Last known contact detail.")
    updated_at: str = Field(default="", description="Last update timestamp.")

class Rider(BaseModel):
    """Optional coverage augmentation on a policy."""
    rider_id: str = Field(..., description="Unique rider identifier.")
    policy_number: str = Field(..., description="Owning policy number.")
    rider_type: Literal["accidental_death_benefit", "waiver_of_premium", "long_term_care", "term_rider", "paid_up_additions_rider"] = Field(..., description="Rider type.")
    benefit_amount: int = Field(0, ge=0, description="Rider-specific benefit amount.")
    premium: float = Field(0.0, ge=0, description="Modal rider premium.")
    active: bool = Field(default=True, description="Whether the rider is in force.")
    terminated_at: Optional[str] = Field(default=None, description="Timestamp when terminated.")

class PremiumPayment(BaseModel):
    """Record of a premium payment posted against a policy."""
    payment_id: str = Field(..., description="Unique payment identifier.")
    policy_number: str = Field(..., description="Owning policy number.")
    received_date: str = Field(..., description="Date received.")
    effective_date: str = Field(..., description="Date applied.")
    premium_mode: Literal["annual", "semi_annual", "quarterly", "monthly"] = Field(..., description="Premium mode.")
    amount: float = Field(..., ge=0, description="Payment amount.")
    status: Literal["accepted", "partial", "credited"] = Field(..., description="Payment status.")
    allocation: Literal["base", "rider", "paid_up_additions"] = Field(..., description="Allocation.")
    remaining_credit: float = Field(0.0, ge=0, description="Credit remaining after covering modal premium.")
    grace_triggered_by: Optional[str] = Field(default=None, description="Reference that triggered grace state.")

class PolicyLoan(BaseModel):
    """Cash-value loan advanced against a policy."""
    loan_id: str = Field(..., description="Unique loan identifier.")
    policy_number: str = Field(..., description="Owning policy number.")
    loan_date: str = Field(..., description="Date advanced.")
    principal: float = Field(..., ge=0, description="Principal amount.")
    interest_rate: float = Field(0.05, ge=0, description="Annual interest rate.")
    interest_accrued: float = Field(0.0, ge=0, description="Accrued interest.")
    outstanding_balance: float = Field(..., ge=0, description="Principal plus accrued interest.")
    status: Literal["active", "paid", "foreclosed"] = Field(default="active", description="Loan status.")
    created_at: str = Field(default="", description="Creation timestamp.")

class Surrender(BaseModel):
    """A surrender or partial-withdrawal request against cash value."""
    surrender_id: str = Field(..., description="Unique surrender request identifier.")
    policy_number: str = Field(..., description="Owning policy number.")
    request_date: str = Field(..., description="Date requested.")
    type: Literal["full_surrender", "partial_withdrawal"] = Field(..., description="Surrender type.")
    requested_amount: float = Field(0.0, ge=0, description="Amount requested for partial.")
    net_paid_amount: float = Field(0.0, ge=0, description="Net amount payable.")
    status: Literal["pending", "processed", "declined"] = Field(default="pending", description="Surrender status.")
    processed_at: Optional[str] = Field(default=None, description="Timestamp when processed.")

class ClaimDocument(BaseModel):
    """Document attached to a death claim."""
    doc_id: str = Field(..., description="Unique document identifier.")
    claim_id: str = Field(..., description="Owning claim id.")
    document_kind: Literal["death_certificate", "proof_of_beneficiary_right", "proof_of_insured_identity", "policy", "assignment", "other"] = Field(..., description="Document kind.")
    received_date: str = Field(..., description="Date received.")
    status: Literal["received", "verified"] = Field(default="received", description="Document status.")
    note: Optional[str] = Field(default=None, description="Free-form note.")

class Claim(BaseModel):
    """Death-claim state machine."""
    claim_id: str = Field(..., description="Unique claim identifier.")
    claim_number: str = Field(..., description="Display claim number.")
    policy_number: str = Field(..., description="Owning policy number.")
    deceased_customer_id: str = Field(..., description="Deceased insured customer id.")
    date_of_death: str = Field(..., description="ISO date of death.")
    claimant_beneficiary_id: str = Field(..., description="Claiming beneficiary id.")
    claimed_amount: float = Field(..., ge=0, description="Amount claimed.")
    status: Literal["received", "acknowledged", "investigating", "approved", "denied", "payment_pending", "paid", "closed"] = Field(default="received", description="Claim status.")
    acknowledge_due_date: Optional[str] = Field(default=None, description="Filing + acknowledge days.")
    acknowledged_at: Optional[str] = Field(default=None, description="Acknowledge timestamp.")
    investigation_due_date: Optional[str] = Field(default=None, description="Filing + investigation days.")
    decision_due_date: Optional[str] = Field(default=None, description="Decision + payment days.")
    death_certificate_received: bool = Field(default=False, description="Death certificate received.")
    documents: List[ClaimDocument] = Field(default_factory=list, description="Claim documents.")
    contestability_check: Literal["passed", "pending", "failed"] = Field(default="pending", description="Contestability check.")
    suicide_check: Literal["passed", "pending", "failed"] = Field(default="pending", description="Suicide check.")
    policy_check_passed: bool = Field(default=False, description="Policy was in force at death.")
    interest_from_date: Optional[str] = Field(default=None, description="Interest accrual start.")
    benefit_payable: float = Field(0.0, ge=0, description="Payable benefit.")
    interest_payable: float = Field(0.0, ge=0, description="Payable interest.")
    total_payable: float = Field(0.0, ge=0, description="Total payable.")
    state_filing_required: bool = Field(default=False, description="State unclaimed-property filing required.")
    denial_reason: Optional[str] = Field(default=None, description="Denial reason.")
    denial_citations: List[str] = Field(default_factory=list, description="Denial citations.")
    password_proving_claim: Optional[str] = Field(default=None, description="Escheat search token.")
    decision_at: Optional[str] = Field(default=None, description="Decision date.")
    paid_at: Optional[str] = Field(default=None, description="Payment timestamp.")
    created_at: str = Field(default="", description="Creation timestamp.")
    updated_at: str = Field(default="", description="Last update timestamp.")

class Transaction(BaseModel):
    """Audit ledger entry on a policy."""
    transaction_id: str = Field(..., description="Unique transaction identifier.")
    policy_number: str = Field(..., description="Owning policy number.")
    type: Literal["premium_payment", "lapse", "reinstatement", "loan_advance", "loan_repayment", "loan_foreclosure", "surrender", "withdrawal", "policy_change", "benefit_payment", "interest_payment", "dividend", "paid_up_addition"] = Field(..., description="Transaction type.")
    amount: float = Field(..., description="Transaction amount.")
    posted_date: str = Field(..., description="Posted date.")
    description: str = Field(..., description="Description.")

class Policy(BaseModel):
    """The aggregate root central state machine."""
    policy_number: str = Field(..., description="Unique policy number.")
    product_type: Literal["term_life", "whole_life", "universal_life"] = Field(..., description="Product type.")
    owner_customer_id: str = Field(..., description="Owner customer id.")
    insured_customer_id: str = Field(..., description="Insured customer id.")
    beneficiaries: List[Beneficiary] = Field(default_factory=list, description="Beneficiary schedule.")
    face_amount: int = Field(..., ge=0, description="Death benefit face amount.")
    premium: float = Field(..., ge=0, description="Modal premium amount.")
    premium_mode: Literal["annual", "semi_annual", "quarterly", "monthly"] = Field(..., description="Premium mode.")
    premium_due_date: Optional[str] = Field(default=None, description="Current modal premium due date.")
    next_premium_due_date: Optional[str] = Field(default=None, description="Following due date.")
    issue_date: str = Field(..., description="Issue date.")
    effective_date: str = Field(..., description="Effective date.")
    maturity_date: Optional[str] = Field(default=None, description="Maturity date.")
    term_end_date: Optional[str] = Field(default=None, description="Term end date.")
    policy_anniversary: Optional[str] = Field(default=None, description="Annual anniversary.")
    free_look_end_date: Optional[str] = Field(default=None, description="Free-look window end.")
    grace_period_end: Optional[str] = Field(default=None, description="Grace period end.")
    lapse_date: Optional[str] = Field(default=None, description="Lapse date.")
    reinstatement_cutoff_date: Optional[str] = Field(default=None, description="Reinstatement cutoff.")
    incontestability_end_date: Optional[str] = Field(default=None, description="Contestability end.")
    suicide_exclusion_end_date: Optional[str] = Field(default=None, description="Suicide exclusion end.")
    suicide_reinstate_end_date: Optional[str] = Field(default=None, description="Suicide exclusion restart after reinstatement.")
    cash_value: float = Field(default=0.0, ge=0, description="Accumulated cash value.")
    cash_value_loan_available: float = Field(default=0.0, ge=0, description="Loan capacity.")
    net_cash_surrender_value: float = Field(default=0.0, ge=0, description="Net surrender value.")
    surrender_charge: float = Field(default=0.0, ge=0, description="Surrender charge.")
    paid_up_additions: float = Field(default=0.0, ge=0, description="Accumulated paid-up additions.")
    death_benefit_reduction: float = Field(default=0.0, ge=0, description="Benefit reduction due to loans.")
    outstanding_loan_balance: float = Field(default=0.0, ge=0, description="Sum of active loans.")
    status: Literal["free_look_pending", "in_force", "in_grace", "lapsed", "reinstatement_pending", "surrendered", "terminated_date", "paid", "void"] = Field(default="free_look_pending", description="Policy status.")
    status_reason: Optional[str] = Field(default=None, description="Status reason.")
    in_force_flag: bool = Field(default=False, description="True when in_force or in_grace.")
    riders: List[Rider] = Field(default_factory=list, description="Riders on the policy.")
    loans: List[PolicyLoan] = Field(default_factory=list, description="Policy loans.")
    surrenders: List[Surrender] = Field(default_factory=list, description="Surrender requests.")
    transactions: List[Transaction] = Field(default_factory=list, description="Ledger transactions.")
    payments: List[PremiumPayment] = Field(default_factory=list, description="Premium payments.")
    lapse_notice_sent_at: Optional[str] = Field(default=None, description="Lapse notice timestamp.")
    escheatable: bool = Field(default=False, description="Escheatable flag.")
    created_at: str = Field(default="", description="Creation timestamp.")
    updated_at: str = Field(default="", description="Last update timestamp.")

class LifeInsurancePolicyClaimsDeskState(BaseModel):
    """Top-level scenario model holding the full desk state."""
    current_time: str = Field(default="2027-10-01T00:00:00Z", description="Current time ISO-8601.")
    profile: CarrierProfile = Field(default_factory=CarrierProfile, description="Carrier profile and clock.")
    customers: Dict[str, Customer] = Field(default={}, description="Customers keyed by customer_id.")
    policies: Dict[str, Policy] = Field(default={}, description="Policies keyed by policy_number.")
    claims: Dict[str, Claim] = Field(default={}, description="Claims keyed by claim_id.")
    customer_seq: int = Field(default=0, description="Customer id counter.")
    policy_seq: int = Field(default=0, description="Policy number counter.")
    beneficiary_seq: int = Field(default=0, description="Beneficiary id counter.")
    claim_seq: int = Field(default=0, description="Claim id counter.")
    doc_seq: int = Field(default=0, description="Document id counter.")
    loan_seq: int = Field(default=0, description="Loan id counter.")
    surrender_seq: int = Field(default=0, description="Surrender id counter.")
    payment_seq: int = Field(default=0, description="Payment id counter.")
    txn_seq: int = Field(default=0, description="Transaction id counter.")
    request_seq: int = Field(default=0, description="Request id counter.")
    dl_seq: int = Field(default=0, description="Deadline counter.")

DATABASE_SCHEMA = [
    CarrierPolicyWindows, CarrierProfile, Customer, Beneficiary, Rider, PremiumPayment,
    PolicyLoan, Surrender, ClaimDocument, Claim, Transaction, Policy,
    LifeInsurancePolicyClaimsDeskState,
]

AUTHORING_POLICY = {
    "seed": ["/customers", "/profile"],
    "advance": ["/current_time"],
    "protected": [
        "/customers/*/customer_id", "/policies/*/policy_number", "/claims/*/claim_id",
        "/policies/*/beneficiaries/*/beneficiary_id", "/claims/*/claim_number",
    ],
    "collections": {
        "/customers": {"key": "customer_id", "counter": "/customer_seq"},
        "/policies": {"key": "policy_number", "counter": "/policy_seq"},
        "/claims": {"key": "claim_id", "counter": "/claim_seq"},
    },
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Domain-invariant authoring checks. Never mutates inputs."""
    if mode not in ("seed", "advance"):
        return
    # Ensure protected identity fields never change.
    for key in ("customer_id", "policy_number", "claim_id"):
        b = before.get(key)
        a = after.get(key)
        if b is not None and a is not None and b != a:
            raise ValueError(f"Protected field {key} changed from {b} to {a}")


# ---------------------------------------------------------------------------
# Environment Class
# ---------------------------------------------------------------------------

class LifeInsurancePolicyClaimsDesk:
    def __init__(self, config: dict):
        self.config = LifeInsurancePolicyClaimsDeskState(**config)
        self._seed_defaults()

    # ---------------- Helpers ----------------

    def _seed_defaults(self):
        """Seed reference customers and a realistic fixture policy if none exist."""
        if not self.config.customers:
            c1 = self._new_customer("Alex Chen", "individual", "***-**-4211", "1980-04-12",
                                    "88 Market St, NY, NY 10001", "alex.chen@example.com", "+1-212-555-0143")
            c2 = self._new_customer("Maria Chen", "individual", "***-**-7788", "1982-06-20",
                                    "88 Market St, NY, NY 10001", "maria.chen@example.com", "+1-212-555-0177")
            c3 = self._new_customer("David Chen", "individual", "***-**-9901", "2010-09-01",
                                    "88 Market St, NY, NY 10001", "", "")
            c_trust = self._new_customer("Chen Family Trust", "trust", "", "", "12 Trust Ln, NY", "", "")
        # Seed one in-force whole-life policy on Alex (insured) with Maria beneficiary.
        if not self.config.policies and self.config.customers:
            owner = "CUS-000001"
            insured = "CUS-000001"
            # issue policy in the past so clocks are past free-look
            self._issue_policy_internal("whole_life", 250000, 1875.50, "annual", owner, insured,
                                        [{"customer_id": "CUS-000002", "name": "Maria Chen",
                                          "relationship": "spouse", "share_pct": 100, "basis": "primary"}],
                                        [], "2026-03-02", "2026-03-02", "2076-03-02", None)
            pol = self.config.policies["LIFE-000001"]
            pol.status = "in_force"
            pol.status_reason = "Free-look expired; premiums current"
            pol.in_force_flag = True
            pol.free_look_end_date = "2026-03-22"
            pol.premium_due_date = "2027-03-02"
            pol.next_premium_due_date = "2028-03-02"
            pol.cash_value = 12000.0
            pol.cash_value_loan_available = 11500.0
            pol.surrender_charge = 0.0
            pol.net_cash_surrender_value = 12000.0
            self._transaction("LIFE-000001", "policy_change", 0.0, "2026-03-22", "Free-look expired; policy in force")

    def _now(self) -> str:
        return self.config.current_time[:10]

    def _request_id(self) -> str:
        # Pure deterministic derivation so reads/refusals never mutate state.
        return f"req_{self.config.current_time}"

    def _error(self, code, message, type="invalid_argument", **extra):
        body = {"code": code, "type": type, "message": message}
        body.update(extra)
        body["request_id"] = self._request_id()
        return {"error": body}

    def _new_customer(self, name, ctype, ssn, dob, address, email, phone, status="active"):
        self.config.customer_seq += 1
        cid = f"CUS-{self.config.customer_seq:06d}"
        ts = self.config.current_time
        c = Customer(customer_id=cid, customer_name=name, customer_type=ctype, ssn_masked=ssn,
                     dob=dob, address=address, email=email, phone=phone, status=status,
                     created_at=ts, updated_at=ts)
        self.config.customers[cid] = c
        return c

    def _new_policy_number(self) -> str:
        self.config.policy_seq += 1
        return f"LIFE-{self.config.policy_seq:06d}"

    def _issue_policy_internal(self, product_type, face_amount, premium, premium_mode,
                               owner_id, insured_id, beneficiary_inputs, rider_inputs,
                               issue_date, effective_date, maturity_date, term_end_date):
        win = self.config.profile.policy_windows
        pol_no = self._new_policy_number()
        ts = self.config.current_time
        free_look_end = self._add_days(effective_date, win.free_look_days)
        incontestability_end = self._add_months(issue_date, win.incontestability_months)
        suicide_exclusion_end = self._add_months(issue_date, win.suicide_exclusion_months)
        premium_due = self._add_modal(effective_date, premium_mode)
        next_due = self._add_modal(premium_due, premium_mode)
        benes = []
        for b in beneficiary_inputs:
            self.config.beneficiary_seq += 1
            bid = f"BEN-{self.config.beneficiary_seq:06d}"
            benes.append(Beneficiary(beneficiary_id=bid, policy_number=pol_no,
                                     customer_id=b.get("customer_id"),
                                     name=b.get("name", ""),
                                     relationship=b.get("relationship", "other"),
                                     share_pct=b.get("share_pct", 0),
                                     basis=b.get("basis", "primary"),
                                     status="active",
                                     last_known_contact=b.get("last_known_contact", ""),
                                     updated_at=ts))
        riders = []
        for r in rider_inputs:
            self.config.beneficiary_seq += 1  # reuse seq for rider ids
            riders.append(Rider(rider_id=f"RID-{self.config.beneficiary_seq:06d}",
                                policy_number=pol_no, rider_type=r.get("rider_type"),
                                benefit_amount=r.get("benefit_amount", 0),
                                premium=r.get("premium", 0.0), active=True))
        has_cash = product_type in ("whole_life", "universal_life")
        pol = Policy(policy_number=pol_no, product_type=product_type,
                     owner_customer_id=owner_id, insured_customer_id=insured_id,
                     beneficiaries=benes, face_amount=face_amount, premium=premium,
                     premium_mode=premium_mode, premium_due_date=premium_due,
                     next_premium_due_date=next_due, issue_date=issue_date,
                     effective_date=effective_date, maturity_date=maturity_date,
                     term_end_date=term_end_date, policy_anniversary=issue_date,
                     free_look_end_date=free_look_end, grace_period_end=None,
                     incontestability_end_date=incontestability_end,
                     suicide_exclusion_end_date=suicide_exclusion_end,
                     cash_value=0.0 if not has_cash else 0.0,
                     cash_value_loan_available=0.0,
                     net_cash_surrender_value=0.0, surrender_charge=0.0,
                     paid_up_additions=0.0, death_benefit_reduction=0.0,
                     outstanding_loan_balance=0.0, status="free_look_pending",
                     status_reason="Issued; free-look window open",
                     in_force_flag=False, riders=riders,
                     created_at=ts, updated_at=ts)
        self.config.policies[pol_no] = pol
        self._transaction(pol_no, "policy_change", premium, issue_date, "Policy issued; first premium due")
        return pol

    def _transaction(self, policy_number, ttype, amount, posted_date, description):
        self.config.txn_seq += 1
        t = Transaction(transaction_id=f"TXN-{self.config.txn_seq:06d}",
                        policy_number=policy_number, type=ttype, amount=round(amount, 2),
                        posted_date=posted_date, description=description)
        if policy_number in self.config.policies:
            self.config.policies[policy_number].transactions.append(t)
            self.config.policies[policy_number].updated_at = self.config.current_time
        return t

    # ---------------- Date helpers ----------------

    @staticmethod
    def _parse(d: str):
        from datetime import date
        return date.fromisoformat(d)

    @staticmethod
    def _valid_date(d: str) -> bool:
        """Strictly validate an ISO calendar date string (rejects 2025-02-31)."""
        if not d:
            return False
        try:
            LifeInsurancePolicyClaimsDesk._parse(d)
            return True
        except ValueError:
            return False

    @staticmethod
    def _fmt(d):
        return d.isoformat()

    def _add_days(self, d: str, days: int) -> str:
        from datetime import timedelta
        return self._fmt(self._parse(d) + timedelta(days=days))

    def _add_months(self, d: str, months: int) -> str:
        from datetime import date
        dt = self._parse(d)
        total = dt.month - 1 + months
        year = dt.year + total // 12
        month = total % 12 + 1
        day = min(dt.day, 28)
        return self._fmt(date(year, month, day))

    def _add_modal(self, d: str, mode: str) -> str:
        months = {"annual": 12, "semi_annual": 6, "quarterly": 3, "monthly": 1}[mode]
        return self._add_months(d, months)

    def _days_between(self, a: str, b: str) -> int:
        return (self._parse(b) - self._parse(a)).days

    def _compose_ts(self, date_str: str, hms: str = "T00:00:00Z") -> str:
        return f"{date_str}{hms}"

    # ---------------- Stock cash value accumulation ----------------

    def _accrue_cash_value(self, pol: Policy):
        """Accrue monthly cash value to today for whole/universal products (idempotent snapshot)."""
        if pol.product_type not in ("whole_life", "universal_life") or not pol.in_force_flag:
            return
        # Simplistic accrual: grow cash value deterministically from effective date.
        months = max(0, self._months_since(pol.effective_date, self._now()))
        target = round(pol.face_amount * 0.0012 * months, 2)
        if target > pol.cash_value:
            pol.cash_value = target
        self._recompute_values(pol)

    def _months_since(self, start: str, end: str) -> int:
        s = self._parse(start)
        e = self._parse(end)
        return max(0, (e.year - s.year) * 12 + (e.month - s.month))

    def _recompute_values(self, pol: Policy):
        """Recompute loan-available, net surrender value, surrender charge, benefit reduction."""
        win = self.config.profile.policy_windows
        months_since = self._months_since(pol.effective_date, self._now())
        if months_since < win.surrender_charge_months:
            pol.surrender_charge = round(pol.cash_value * 0.02, 2)
        else:
            pol.surrender_charge = 0.0
        pol.outstanding_loan_balance = round(sum(l.outstanding_balance for l in pol.loans if l.status == "active"), 2)
        pol.net_cash_surrender_value = round(max(0.0, pol.cash_value - pol.surrender_charge - pol.outstanding_loan_balance), 2)
        pol.cash_value_loan_available = round(max(0.0, pol.cash_value - pol.outstanding_loan_balance), 2)
        pol.death_benefit_reduction = pol.outstanding_loan_balance

    # ---------------- Compliance / deadlines ----------------

    def _derive_deadlines(self, pol=None, claim=None):
        """Build a list of Deadline dicts for the given scope (None = all)."""
        win = self.config.profile.policy_windows
        today = self._parse(self._now())
        out = []
        for p in self.config.policies.values():
            if pol is not None and p.policy_number != pol:
                continue
            items = []
            # free_look_expiry
            if p.status == "free_look_pending" and p.free_look_end_date:
                items.append(("free_look_expiry", p.free_look_end_date,
                              "Policy must be returned before the free-look window closes."))
            # premium_due
            if p.premium_due_date and p.status in ("free_look_pending", "in_force"):
                items.append(("premium_due", p.premium_due_date,
                              "Modal premium must be paid on or before the due date."))
            # grace_end
            if p.status == "in_grace" and p.grace_period_end:
                items.append(("grace_end", p.grace_period_end,
                              "Grace period ends; unpaid premium will lapse the policy."))
            # reinstatement_cutoff
            if p.status == "lapsed" and p.reinstatement_cutoff_date:
                items.append(("reinstatement_cutoff", p.reinstatement_cutoff_date,
                              "Reinstatement must be completed before the cutoff date."))
            # incontestability_end
            if p.incontestability_end_date and p.status in ("in_force", "in_grace"):
                items.append(("incontestability_end", p.incontestability_end_date,
                              "After this date the policy is incontestable."))
            # suicide_exclusion_end
            end = self._suicide_end(p)
            if end and p.status in ("in_force", "in_grace"):
                items.append(("suicide_exclusion_end", end,
                              "After this date suicide is no longer excluded."))
            # loan_foreclosure
            if p.loans and p.status in ("in_force", "in_grace"):
                ltv_date = self._foreclosure_date(p)
                if ltv_date:
                    items.append(("loan_foreclosure", ltv_date,
                                  "Outstanding loan reached net cash surrender value; policy must be foreclosed."))
            # escheat
            if p.escheatable and p.lapse_notice_sent_at:
                items.append(("escheat", self._add_months(self._now(), win.escheat_after_months),
                              "Unclaimed benefit must be remitted to the state unclaimed-property office."))
            for kind, due, cons in items:
                out.append(self._deadline(p.policy_number, "policy", kind, p.effective_date, due, cons))
        # claims
        for c in self.config.claims.values():
            if claim is not None and c.claim_id != claim:
                continue
            items = []
            if not c.acknowledged_at:
                items.append(("claim_acknowledge", c.acknowledge_due_date,
                              "Claim must be acknowledged within 15 days."))
            if c.status in ("received", "acknowledged", "investigating"):
                items.append(("claim_investigate", c.investigation_due_date,
                              "Investigation must be completed within 45 days of the claim."))
            if c.status == "approved":
                items.append(("claim_payment", c.decision_due_date,
                              "Approved benefit must be paid within 30 days of decision."))
            if c.status == "approved" and c.interest_from_date:
                items.append(("interest_period", c.decision_due_date,
                              "Statutory interest accrues from date of death to payment."))
            if c.state_filing_required:
                p = self.config.policies.get(c.policy_number)
                base = c.paid_at[:10] if c.paid_at else self._now()
                items.append(("escheat", self._add_months(base, win.escheat_after_months),
                              "Unclaimed benefit must be remitted to the state."))
            for kind, due, cons in items:
                if due:
                    out.append(self._deadline(c.claim_id, "claim", kind, c.date_of_death, due, cons))
        return out

    def _foreclosure_date(self, pol: Policy) -> Optional[str]:
        if pol.outstanding_loan_balance <= 0:
            return None
        net = pol.cash_value - pol.surrender_charge
        if pol.outstanding_loan_balance >= net and net > 0:
            # foreclosure is now due
            return self._now()
        # forecast at current loan growth
        return None

    def _deadline(self, subject_id, subject_type, kind, basis, due, cons):
        # Deterministic id derived from subject and kind (no state mutation on read).
        tag = subject_id.replace("-", "")[-6:]
        kind_codes = ["free_look_expiry", "grace_end", "premium_due", "reinstatement_cutoff",
                      "incontestability_end", "suicide_exclusion_end", "loan_foreclosure",
                      "claim_acknowledge", "claim_investigate", "claim_payment", "interest_period", "escheat"]
        kc = f"{kind_codes.index(kind) + 1:02d}" if kind in kind_codes else "00"
        today = self._parse(self._now())
        due_d = self._parse(due)
        days = (due_d - today).days
        status = "overdue" if days < 0 else "open"
        return {"deadline_id": f"DL-{tag}-{kc}", "kind": kind,
                "subject_type": subject_type, "subject_id": subject_id,
                "basis_date": basis, "due_date": due, "days_remaining": days,
                "status": status, "consequence": cons}

    def _suicide_end(self, pol: Policy) -> Optional[str]:
        ends = []
        if pol.suicide_exclusion_end_date:
            ends.append(self._parse(pol.suicide_exclusion_end_date))
        if pol.suicide_reinstate_end_date:
            ends.append(self._parse(pol.suicide_reinstate_end_date))
        if not ends:
            return None
        return self._fmt(max(ends))

    def _next_deadline(self, pol: Policy):
        """Smallest (soonest) open deadline for a policy."""
        best = None
        for d in self._derive_deadlines(pol=pol.policy_number):
            if d["subject_type"] != "policy":
                continue
            dr = d["days_remaining"]
            # prefer the earliest; premium_due far future shouldn't dominate grace etc
            if best is None or dr < best["days_remaining"]:
                best = d
        if best is None:
            return None
        return {"kind": best["kind"], "basis_date": best["basis_date"],
                "due_date": best["due_date"], "days_remaining": best["days_remaining"],
                "status": best["status"]}

    def _claim_summary(self, c: Claim):
        return {"claim_id": c.claim_id, "claim_number": c.claim_number,
                "policy_number": c.policy_number, "deceased_customer_id": c.deceased_customer_id,
                "date_of_death": c.date_of_death, "status": c.status,
                "acknowledge_due_date": c.acknowledge_due_date,
                "investigation_due_date": c.investigation_due_date,
                "decision_due_date": c.decision_due_date,
                "payment_due_date": c.decision_due_date,
                "benefit_payable": c.benefit_payable}

    def _beneficiary_by_id(self, pol: Policy, bid: str) -> Optional[Beneficiary]:
        for b in pol.beneficiaries:
            if b.beneficiary_id == bid:
                return b
        return None

    def _claim_overdue(self, c: Claim) -> bool:
        for d in self._derive_deadlines(claim=c.claim_id):
            if d["status"] == "overdue":
                return True
        return False

    # ---------------- Public tools ----------------

    @tool
    def get_desk_profile(self) -> dict:
        """Read the carrier identity, policy windows, holiday calendar, and simulated today.

        Returns:
            The current CarrierProfile singleton.
        """
        result = self.config.profile.model_dump()
        result["today"] = self._now()
        return result

    @tool
    def get_reference_data(self, table: Optional[str] = None, query: Optional[str] = None,
                           limit: int = 20) -> dict:
        """Resolve enumeration tables and the default policy_windows.

        Args:
            table: Reference table name.
            query: Optional substring filter on codes.
            limit: Maximum rows to return.

        Returns:
            The requested reference rows.
        """
        refs = {
            "product_type": ["term_life", "whole_life", "universal_life"],
            "policy_status": ["free_look_pending", "in_force", "in_grace", "lapsed", "reinstatement_pending", "surrendered", "terminated_date", "paid", "void"],
            "premium_mode": ["annual", "semi_annual", "quarterly", "monthly"],
            "beneficiary_relationship": ["spouse", "child", "parent", "sibling", "trust", "estate", "charity", "other"],
            "beneficiary_basis": ["primary", "contingent"],
            "rider_type": ["accidental_death_benefit", "waiver_of_premium", "long_term_care", "term_rider", "paid_up_additions_rider"],
            "loan_status": ["active", "paid", "foreclosed"],
            "surrender_type": ["full_surrender", "partial_withdrawal"],
            "claim_status": ["received", "acknowledged", "investigating", "approved", "denied", "payment_pending", "paid", "closed"],
            "claim_document_kind": ["death_certificate", "proof_of_beneficiary_right", "proof_of_insured_identity", "policy", "assignment", "other"],
            "claim_decision": ["approve", "deny_contestability", "deny_suicide_exclusion", "deny_policy_not_in_force", "deny_beneficiary_right"],
            "transaction_type": ["premium_payment", "lapse", "reinstatement", "loan_advance", "loan_repayment", "loan_foreclosure", "surrender", "withdrawal", "policy_change", "benefit_payment", "interest_payment", "dividend", "paid_up_addition"],
            "deadline_kind": ["free_look_expiry", "grace_end", "premium_due", "reinstatement_cutoff", "incontestability_end", "suicide_exclusion_end", "loan_foreclosure", "claim_acknowledge", "claim_investigate", "claim_payment", "interest_period", "escheat"],
            "escheat_state_agency": ["NY State Comptroller Unclaimed Funds", "CA State Controller Unclaimed Property", "TX Comptroller Unclaimed Property", "IL State Treasurer Unclaimed Property", "FL Dept of Financial Services Unclaimed Property"],
        }
        if table == "policy_windows":
            return {"table": "policy_windows", "data": self.config.profile.policy_windows.model_dump(), "total_count": 1,
                    "request_id": self._request_id()}
        if table is not None and table not in refs:
            return self._error("unknown_table", f"Reference table '{table}' does not exist.", type="invalid_argument")
        rows = refs.get(table) if table else sorted(sum(refs.values(), []))
        if query:
            rows = [r for r in rows if query.lower() in r.lower()]
        rows = rows[:limit]
        return {"table": table, "data": [{"code": r} for r in rows], "total_count": len(rows),
                "request_id": self._request_id()}

    @tool
    def search_customers(self, customer_name: Optional[str] = None,
                         customer_type: Optional[str] = None, limit: int = 20) -> dict:
        """Find owner/insured/beneficiary customer records by name or type.

        Args:
            customer_name: Substring to match against customer_name.
            customer_type: One of individual/trust/estate/charity.
            limit: Maximum rows to return.

        Returns:
            Matching customers.
        """
        rows = []
        for c in self.config.customers.values():
            if customer_name and customer_name.lower() not in c.customer_name.lower():
                continue
            if customer_type and c.customer_type != customer_type:
                continue
            rows.append({"customer_id": c.customer_id, "customer_name": c.customer_name,
                         "customer_type": c.customer_type, "status": c.status, "dob": c.dob})
        rows.sort(key=lambda x: x["customer_id"])
        rows = rows[:limit]
        return {"data": rows, "has_more": False, "total_count": len(rows), "request_id": self._request_id()}

    @tool
    def get_customer(self, customer_id: Optional[str] = None) -> dict:
        """Read one Customer record.

        Args:
            customer_id: Customer identifier.

        Returns:
            The full Customer aggregate.
        """
        c = self.config.customers.get(customer_id)
        if c is None:
            return self._error("customer_not_found", f"Customer {customer_id} does not exist.", type="not_found")
        return c.model_dump()

    @tool
    def create_customer(self, customer_name: Optional[str] = None,
                        customer_type: Optional[str] = None, ssn_masked: Optional[str] = None,
                        dob: Optional[str] = None, address: Optional[str] = None,
                        email: Optional[str] = None, phone: Optional[str] = None) -> dict:
        """Onboard a counterparty master row.

        Args:
            customer_name: Name of the customer.
            customer_type: One of individual/trust/estate/charity.
            ssn_masked: Masked SSN.
            dob: ISO date of birth.
            address: Street address.
            email: Email address.
            phone: Phone number.

        Returns:
            The created Customer.
        """
        if not customer_name:
            return self._error("invalid_request", "customer_name is required.")
        if customer_type not in ("individual", "trust", "estate", "charity"):
            return self._error("invalid_request", f"customer_type '{customer_type}' is invalid.")
        if dob and not self._valid_date(dob):
            return self._error("invalid_request", f"dob '{dob}' is not a valid ISO calendar date.")
        c = self._new_customer(customer_name, customer_type, ssn_masked or "", dob or "",
                               address or "", email or "", phone or "")
        return c.model_dump()

    @tool
    def list_policies(self, status: Optional[str] = None, product_type: Optional[str] = None,
                      owner_customer_id: Optional[str] = None,
                      insured_customer_id: Optional[str] = None, limit: int = 20) -> dict:
        """Work queue of policies by filter, attaching the next open deadline.

        Args:
            status: Filter by policy status.
            product_type: Filter by product type.
            owner_customer_id: Filter by owner.
            insured_customer_id: Filter by insured.
            limit: Maximum rows.

        Returns:
            Policy summary records.
        """
        rows = []
        for p in self.config.policies.values():
            if status and p.status != status:
                continue
            if product_type and p.product_type != product_type:
                continue
            if owner_customer_id and p.owner_customer_id != owner_customer_id:
                continue
            if insured_customer_id and p.insured_customer_id != insured_customer_id:
                continue
            rows.append({"policy_number": p.policy_number, "status": p.status,
                         "product_type": p.product_type, "insured_customer_id": p.insured_customer_id,
                         "face_amount": p.face_amount, "next_deadline": self._next_deadline(p)})
        rows.sort(key=lambda x: x["policy_number"])
        rows = rows[:limit]
        return {"data": rows, "has_more": False, "total_count": len(rows), "request_id": self._request_id()}

    @tool
    def get_policy(self, policy_number: Optional[str] = None) -> dict:
        """Read one Policy aggregate with children and derived clocks.

        Args:
            policy_number: Policy number.

        Returns:
            The full Policy record.
        """
        p = self.config.policies.get(policy_number)
        if p is None:
            return self._error("policy_not_found", f"Policy {policy_number} does not exist.", type="not_found")
        # Compute derived cash values into a copy; never mutate live state on read.
        copy_p = p.model_copy(deep=True)
        self._recompute_values(copy_p)
        return copy_p.model_dump()

    @tool
    def issue_policy(self, product_type: Optional[str] = None, face_amount: Optional[int] = None,
                     premium: Optional[float] = None, premium_mode: Optional[str] = None,
                     owner_customer_id: Optional[str] = None, insured_customer_id: Optional[str] = None,
                     beneficiaries: Optional[list] = None, riders: Optional[list] = None,
                     issue_date: Optional[str] = None, effective_date: Optional[str] = None,
                     maturity_date: Optional[str] = None, term_end_date: Optional[str] = None) -> dict:
        """Issue a bound policy at the policy date.

        Args:
            product_type: One of term_life/whole_life/universal_life.
            face_amount: Death benefit face amount.
            premium: Modal premium amount.
            premium_mode: One of annual/semi_annual/quarterly/monthly.
            owner_customer_id: Owner customer id.
            insured_customer_id: Insured customer id.
            beneficiaries: List of beneficiary dicts.
            riders: List of rider dicts.
            issue_date: ISO date of issue.
            effective_date: ISO coverage effective date.
            maturity_date: ISO maturity date.
            term_end_date: ISO term end date.

        Returns:
            The issued Policy.
        """
        if product_type not in ("term_life", "whole_life", "universal_life"):
            return self._error("invalid_request", "product_type is invalid.", policy_number=None)
        if premium_mode not in ("annual", "semi_annual", "quarterly", "monthly"):
            return self._error("invalid_request", "premium_mode is invalid.", policy_number=None)
        if not face_amount or face_amount <= 0:
            return self._error("invalid_request", "face_amount must be positive.", policy_number=None)
        if not premium or premium <= 0:
            return self._error("invalid_request", "premium must be positive.", policy_number=None)
        if owner_customer_id not in self.config.customers:
            return self._error("customer_not_found", f"Owner {owner_customer_id} does not exist.", type="not_found", policy_number=None)
        if insured_customer_id not in self.config.customers:
            return self._error("customer_not_found", f"Insured {insured_customer_id} does not exist.", type="not_found", policy_number=None)
        if not issue_date or not effective_date:
            return self._error("invalid_request", "issue_date and effective_date are required.", policy_number=None)
        for dname, dval in (("issue_date", issue_date), ("effective_date", effective_date),
                            ("maturity_date", maturity_date), ("term_end_date", term_end_date)):
            if dval and not self._valid_date(dval):
                return self._error("invalid_request", f"{dname} '{dval}' is not a valid ISO calendar date.", policy_number=None)
        if not beneficiaries:
            return self._error("invalid_beneficiary_schedule", "At least one beneficiary is required.", type="invalid_state", policy_number=None)
        for b in beneficiaries:
            if not isinstance(b, dict):
                return self._error("invalid_beneficiary_schedule", "Each beneficiary must be an object with customer_id, name, relationship, and share_pct.", type="invalid_input", policy_number=None)
        # validate beneficiary schedule
        try:
            primary_sum = sum(int(b.get("share_pct", 0)) for b in beneficiaries if b.get("basis", "primary") == "primary")
        except (TypeError, ValueError):
            return self._error("invalid_beneficiary_schedule", "Beneficiary share_pct must be integers.", type="invalid_state", policy_number=None)
        if primary_sum != 100:
            return self._error("invalid_beneficiary_schedule", "Primary beneficiary shares must sum to 100.", type="invalid_state", policy_number=None)
        for b in beneficiaries:
            if b.get("customer_id") not in self.config.customers:
                return self._error("customer_not_found", f"Beneficiary customer {b.get('customer_id')} does not exist.", type="not_found", policy_number=None)
            rel = b.get("relationship")
            if rel not in ("spouse", "child", "parent", "sibling", "trust", "estate", "charity", "other"):
                return self._error("invalid_beneficiary_schedule", f"Beneficiary relationship '{rel}' is invalid.", type="invalid_state", policy_number=None)
        for r in (riders or []):
            if not isinstance(r, dict):
                return self._error("invalid_rider", "Each rider must be an object with rider_type, benefit_amount, and premium.", type="invalid_input", policy_number=None)
        pol = self._issue_policy_internal(product_type, face_amount, premium, premium_mode,
                                          owner_customer_id, insured_customer_id,
                                          beneficiaries or [], riders or [],
                                          issue_date, effective_date, maturity_date, term_end_date)
        return pol.model_dump()

    @tool
    def record_premium_payment(self, policy_number: Optional[str] = None,
                               received_date: Optional[str] = None,
                               effective_date: Optional[str] = None,
                               amount: Optional[float] = None,
                               premium_mode: Optional[str] = None,
                               allocation: str = "base") -> dict:
        """Post a premium payment and manage grace revival.

        Args:
            policy_number: Policy number.
            received_date: Date received.
            effective_date: Date applied.
            amount: Payment amount.
            premium_mode: Premium mode at payment.
            allocation: One of base/rider/paid_up_additions.

        Returns:
            The updated policy.
        """
        p = self.config.policies.get(policy_number)
        if p is None:
            return self._error("policy_not_found", f"Policy {policy_number} does not exist.", type="not_found")
        if allocation not in ("base", "rider", "paid_up_additions"):
            return self._error("invalid_request", f"allocation '{allocation}' is invalid.", policy_number=policy_number)
        if amount is None or amount <= 0:
            return self._error("invalid_request", "amount must be positive.", policy_number=policy_number)
        for dname, dval in (("effective_date", effective_date), ("received_date", received_date)):
            if dval and not self._valid_date(dval):
                return self._error("invalid_request", f"{dname} '{dval}' is not a valid ISO calendar date.", policy_number=policy_number)
        eff = effective_date or received_date or self._now()
        if p.status == "lapsed":
            return self._error("premium_payment_not_accepted",
                               "Payment on a lapsed policy cannot be applied outside the grace period.",
                               type="invalid_state", policy_number=policy_number)
        if p.status in ("paid", "void", "surrendered", "terminated_date"):
            return self._error("premium_payment_not_accepted",
                               f"Payment cannot be applied to a {p.status} policy.",
                               type="invalid_state", policy_number=policy_number)
        self.config.payment_seq += 1
        pid = f"PAY-{self.config.payment_seq:06d}"
        debt = p.premium
        remaining = round(amount - debt, 2)
        status = "accepted" if remaining >= 0 else "partial"
        self.config.policies[policy_number].payments.append(PremiumPayment(
            payment_id=pid, policy_number=policy_number, received_date=received_date or eff,
            effective_date=eff, premium_mode=premium_mode or p.premium_mode, amount=amount,
            status=status, allocation=allocation, remaining_credit=max(0.0, remaining),
            grace_triggered_by=None))
        p.updated_at = self.config.current_time
        if remaining < 0:
            # partial payment: stays in force if currently, does not advance due
            self._transaction(policy_number, "premium_payment", amount, eff,
                              f"{'Partial' if status == 'partial' else 'Accepted'} premium payment ({status})")
            return p.model_dump()
        # full payment covers current due
        if p.status == "in_grace":
            p.status = "in_force"
            p.status_reason = "Premium paid within grace; policy revived"
            p.in_force_flag = True
            p.grace_period_end = None
        elif p.status == "free_look_pending":
            p.status = "in_force"
            p.status_reason = "First premium paid; policy in force"
            p.in_force_flag = True
        # accrue cash value
        if p.product_type in ("whole_life", "universal_life"):
            p.cash_value = round(p.cash_value + p.premium * 0.9, 2)
            self._recompute_values(p)
        # advance premium due
        p.premium_due_date = p.next_premium_due_date
        p.next_premium_due_date = self._add_modal(p.premium_due_date, p.premium_mode)
        self._transaction(policy_number, "premium_payment", amount, eff,
                          f"{status.title()} premium payment")
        return p.model_dump()

    @tool
    def exercise_free_look(self, policy_number: Optional[str] = None,
                           effective_date: Optional[str] = None) -> dict:
        """Allow the owner to return the policy inside the free-look window.

        Args:
            policy_number: Policy number.
            effective_date: ISO date of rescission.

        Returns:
            The voided policy.
        """
        p = self.config.policies.get(policy_number)
        if p is None:
            return self._error("policy_not_found", f"Policy {policy_number} does not exist.", type="not_found")
        if p.status != "free_look_pending":
            return self._error("free_look_expired", "Free-look rescission is only available while the policy is free_look_pending.",
                               type="invalid_state", policy_number=policy_number)
        eff = effective_date or self._now()
        if not self._valid_date(eff):
            return self._error("invalid_request", f"effective_date '{eff}' is not a valid ISO calendar date.", policy_number=policy_number)
        if eff > p.free_look_end_date:
            return self._error("free_look_expired",
                               f"Free-look window ended {p.free_look_end_date}; rescission is no longer available.",
                               type="invalid_state", policy_number=policy_number)
        refund = p.premium + sum(r.premium for r in p.riders if r.active)
        p.status = "void"
        p.status_reason = "Free-look rescission by owner"
        p.in_force_flag = False
        p.updated_at = self.config.current_time
        self._transaction(policy_number, "surrender", refund, eff, "Free-look rescission")
        return {"policy_number": p.policy_number, "status": p.status,
                "status_reason": p.status_reason, "refund_amount": round(refund, 2),
                "updated_at": p.updated_at}

    @tool
    def lapse_policy(self, policy_number: Optional[str] = None, as_of: Optional[str] = None) -> dict:
        """Move a policy in grace with expired grace to lapsed.

        Args:
            policy_number: Policy number.
            as_of: ISO date of lapse.

        Returns:
            The lapsed policy.
        """
        p = self.config.policies.get(policy_number)
        if p is None:
            return self._error("policy_not_found", f"Policy {policy_number} does not exist.", type="not_found")
        if p.status != "in_grace" or not p.grace_period_end:
            return self._error("grace_not_expired", "Policy is not in grace; cannot lapse.", type="invalid_state", policy_number=policy_number)
        asof = as_of or self._now()
        if not self._valid_date(asof):
            return self._error("invalid_request", f"as_of '{asof}' is not a valid ISO calendar date.", policy_number=policy_number)
        if asof <= p.grace_period_end:
            return self._error("grace_not_expired",
                               f"Grace period ends {p.grace_period_end}; policy cannot lapse before that date.",
                               type="invalid_state", policy_number=policy_number)
        win = self.config.profile.policy_windows
        p.status = "lapsed"
        p.lapse_date = asof
        p.status_reason = "Premium unpaid after grace period; policy lapsed"
        p.in_force_flag = False
        cutoff = self._add_months(asof, win.lapse_reinstatement_months)
        if p.maturity_date and cutoff > p.maturity_date:
            cutoff = p.maturity_date
        p.reinstatement_cutoff_date = cutoff
        p.grace_period_end = None
        p.updated_at = self.config.current_time
        self._transaction(policy_number, "lapse", 0.0, asof,
                          "Policy lapsed; cash value retained as restricted retained value")
        return {"policy_number": p.policy_number, "status": p.status, "lapse_date": p.lapse_date,
                "reinstatement_cutoff_date": p.reinstatement_cutoff_date,
                "grace_period_end": p.grace_period_end, "updated_at": p.updated_at}

    @tool
    def reinstate_policy(self, policy_number: Optional[str] = None,
                         evidence_date: Optional[str] = None,
                         premium_back_payments_total: Optional[float] = None,
                         as_of: Optional[str] = None) -> dict:
        """Reinstate a lapsed policy within the cutoff.

        Args:
            policy_number: Policy number.
            evidence_date: ISO date evidence of insurability was provided.
            premium_back_payments_total: Total past-due premiums plus interest.
            as_of: ISO date of reinstatement.

        Returns:
            The reinstated policy.
        """
        p = self.config.policies.get(policy_number)
        if p is None:
            return self._error("policy_not_found", f"Policy {policy_number} does not exist.", type="not_found")
        if p.status != "lapsed" or not p.reinstatement_cutoff_date:
            return self._error("invalid_state", "Policy is not lapsed or has no reinstatement window.", type="invalid_state", policy_number=policy_number)
        asof = as_of or self._now()
        if not self._valid_date(asof):
            return self._error("invalid_request", f"as_of '{asof}' is not a valid ISO calendar date.", policy_number=policy_number)
        if asof > p.reinstatement_cutoff_date:
            return self._error("reinstatement_cutoff_passed",
                               f"Reinstatement cutoff {p.reinstatement_cutoff_date} has passed.",
                               type="invalid_state", policy_number=policy_number)
        if premium_back_payments_total is None or premium_back_payments_total <= 0:
            return self._error("invalid_request", "premium_back_payments_total must be positive.", policy_number=policy_number)
        win = self.config.profile.policy_windows
        p.status = "in_force"
        p.status_reason = "Policy reinstated"
        p.in_force_flag = True
        p.lapse_date = None
        p.reinstatement_cutoff_date = None
        p.suicide_reinstate_end_date = self._add_months(asof, win.suicide_exclusion_months)
        p.updated_at = self.config.current_time
        self._transaction(policy_number, "reinstatement", premium_back_payments_total, asof,
                          "Policy reinstated with past-due premiums and interest")
        return {"policy_number": p.policy_number, "status": p.status, "lapse_date": None,
                "suicide_reinstate_end_date": p.suicide_reinstate_end_date,
                "premium_due_date": p.premium_due_date, "updated_at": p.updated_at}

    @tool
    def update_beneficiary(self, policy_number: Optional[str] = None,
                           add: Optional[list] = None, update: Optional[list] = None,
                           remove: Optional[list] = None) -> dict:
        """Change beneficiary shares or replace a beneficiary.

        Args:
            policy_number: Policy number.
            add: List of beneficiary dicts to add.
            update: List of {beneficiary_id, ...} dicts to update.
            remove: List of beneficiary_ids to remove.

        Returns:
            The updated policy.
        """
        p = self.config.policies.get(policy_number)
        if p is None:
            return self._error("policy_not_found", f"Policy {policy_number} does not exist.", type="not_found")
        if self._death_benefit_payable(policy_number):
            return self._error("claim_payable", "A death benefit is already payable on this policy; the pre-death beneficiary schedule governs.",
                               type="invalid_state", policy_number=policy_number)
        add = add or []
        update = update or []
        remove = remove or []
        for item in add:
            if not isinstance(item, dict):
                return self._error("invalid_beneficiary_schedule", "Each added beneficiary must be an object.", type="invalid_input", policy_number=policy_number)
        for item in update:
            if not isinstance(item, dict):
                return self._error("invalid_beneficiary_schedule", "Each update item must be an object.", type="invalid_input", policy_number=policy_number)
        # apply removals
        for bid in remove:
            p.beneficiaries = [b for b in p.beneficiaries if b.beneficiary_id != bid]
        # apply updates
        for u in update:
            for b in p.beneficiaries:
                if b.beneficiary_id == u.get("beneficiary_id"):
                    if "share_pct" in u:
                        b.share_pct = int(u["share_pct"])
                    if "relationship" in u:
                        b.relationship = u["relationship"]
                    if "last_known_contact" in u:
                        b.last_known_contact = u["last_known_contact"]
                    b.updated_at = self.config.current_time
        # add new
        for a in add:
            if a.get("customer_id") not in self.config.customers:
                return self._error("customer_not_found", f"Beneficiary customer {a.get('customer_id')} does not exist.",
                                   type="not_found", policy_number=policy_number)
            self.config.beneficiary_seq += 1
            bid = f"BEN-{self.config.beneficiary_seq:06d}"
            p.beneficiaries.append(Beneficiary(beneficiary_id=bid, policy_number=policy_number,
                                               customer_id=a.get("customer_id"),
                                               name=a.get("name", ""),
                                               relationship=a.get("relationship", "other"),
                                               share_pct=a.get("share_pct", 0),
                                               basis=a.get("basis", "primary"),
                                               status="active",
                                               last_known_contact=a.get("last_known_contact", ""),
                                               updated_at=self.config.current_time))
        # validate primary share sum
        primary_total = sum(b.share_pct for b in p.beneficiaries if b.basis == "primary")
        if primary_total != 100:
            return self._error("invalid_beneficiary_schedule", "Primary beneficiary shares must sum to 100.",
                               type="invalid_state", policy_number=policy_number)
        p.updated_at = self.config.current_time
        self._transaction(policy_number, "policy_change", 0.0, self._now(), "Beneficiary schedule updated")
        return {"policy_number": p.policy_number, "beneficiaries": [b.model_dump() for b in p.beneficiaries],
                "updated_at": p.updated_at}

    def _death_benefit_payable(self, policy_number: str) -> bool:
        """True if any claim on the policy has a payable date_of_death in the past."""
        for c in self.config.claims.values():
            if c.policy_number != policy_number:
                continue
            if c.status in ("approved", "payment_pending", "paid"):
                return True
            if c.decision_at and c.status in ("received", "acknowledged", "investigating"):
                return True
        return False

    @tool
    def change_policy_owner(self, policy_number: Optional[str] = None,
                            new_owner_customer_id: Optional[str] = None,
                            effective_date: Optional[str] = None,
                            assignment_document_ref: Optional[str] = None) -> dict:
        """Assign ownership to another customer.

        Args:
            policy_number: Policy number.
            new_owner_customer_id: New owner customer id.
            effective_date: ISO date assignment takes effect.
            assignment_document_ref: Reference to signed assignment.

        Returns:
            The updated policy.
        """
        p = self.config.policies.get(policy_number)
        if p is None:
            return self._error("policy_not_found", f"Policy {policy_number} does not exist.", type="not_found")
        if new_owner_customer_id not in self.config.customers:
            return self._error("customer_not_found", f"Customer {new_owner_customer_id} does not exist.", type="not_found", policy_number=policy_number)
        if self._death_benefit_payable(policy_number):
            return self._error("claim_payable", "A death benefit is already payable on this policy; ownership cannot change.", type="invalid_state", policy_number=policy_number)
        if effective_date and not self._valid_date(effective_date):
            return self._error("invalid_request", f"effective_date '{effective_date}' is not a valid ISO calendar date.", policy_number=policy_number)
        new_owner = self.config.customers[new_owner_customer_id]
        insured = self.config.customers.get(p.insured_customer_id)
        if insured and new_owner.status == "deceased":
            return self._error("no_insurable_interest", "New owner does not have insurable interest in the insured.",
                               type="invalid_state", policy_number=policy_number)
        if protected := self._relationship_to_insured(new_owner_customer_id, p.insured_customer_id):
            pass
        elif new_owner_customer_id == p.insured_customer_id:
            pass
        else:
            return self._error("no_insurable_interest", "New owner does not have insurable interest in the insured.",
                               type="invalid_state", policy_number=policy_number)
        p.owner_customer_id = new_owner_customer_id
        p.updated_at = self.config.current_time
        self._transaction(policy_number, "policy_change", 0.0, effective_date or self._now(),
                          f"Ownership assigned via {assignment_document_ref or 'assignment'}")
        return {"policy_number": p.policy_number, "owner_customer_id": p.owner_customer_id,
                "status": p.status, "updated_at": p.updated_at}

    def _relationship_to_insured(self, owner_id, insured_id) -> str:
        owner = self.config.customers.get(owner_id)
        insured = self.config.customers.get(insured_id)
        if insured and owner and insured.customer_type != "individual":
            return "trust/estate/holder"
        if insured and owner and owner.customer_name.split()[-1] == insured.customer_name.split()[-1]:
            return "relative"
        return ""

    @tool
    def create_policy_loan(self, policy_number: Optional[str] = None,
                           loan_date: Optional[str] = None, principal: Optional[float] = None,
                           interest_rate: Optional[float] = None) -> dict:
        """Advance against cash value, capped at net cash value.

        Args:
            policy_number: Policy number.
            loan_date: ISO date of advance.
            principal: Loan principal.
            interest_rate: Annual interest rate.

        Returns:
            The created loan and updated policy loan fields.
        """
        p = self.config.policies.get(policy_number)
        if p is None:
            return self._error("policy_not_found", f"Policy {policy_number} does not exist.", type="not_found")
        if p.status not in ("in_force", "in_grace"):
            return self._error("invalid_state", "Loans require an in-force policy.", type="invalid_state", policy_number=policy_number)
        if not principal or principal <= 0:
            return self._error("invalid_request", "principal must be positive.", policy_number=policy_number)
        if interest_rate is None or interest_rate < 0:
            return self._error("invalid_request", "interest_rate must be non-negative.", policy_number=policy_number)
        if loan_date and not self._valid_date(loan_date):
            return self._error("invalid_request", f"loan_date '{loan_date}' is not a valid ISO calendar date.", policy_number=policy_number)
        # Compute loan capacity into a copy; never mutate live state on a refusal.
        copy_p = p.model_copy(deep=True)
        self._recompute_values(copy_p)
        if principal > copy_p.cash_value_loan_available:
            return self._error("loan_exceeds_cash_value",
                               f"Requested loan exceeds cash_value_loan_available of {copy_p.cash_value_loan_available:.2f}.",
                               type="invalid_state", policy_number=policy_number)
        self.config.loan_seq += 1
        lid = f"LOAN-{self.config.loan_seq:06d}"
        loan = PolicyLoan(loan_id=lid, policy_number=policy_number, loan_date=loan_date or self._now(),
                          principal=principal, interest_rate=interest_rate, interest_accrued=0.0,
                          outstanding_balance=principal, status="active",
                          created_at=self.config.current_time)
        p.loans.append(loan)
        p.outstanding_loan_balance = round(sum(l.outstanding_balance for l in p.loans if l.status == "active"), 2)
        self._recompute_values(p)
        p.updated_at = self.config.current_time
        self._transaction(policy_number, "loan_advance", principal, loan_date or self._now(),
                          "Policy loan advanced")
        return {"loan_id": lid, "policy_number": policy_number, "loan_date": loan.loan_date,
                "principal": principal, "interest_rate": interest_rate,
                "outstanding_balance": loan.outstanding_balance, "status": loan.status,
                "cash_value_loan_available": p.cash_value_loan_available,
                "outstanding_loan_balance": p.outstanding_loan_balance}

    @tool
    def repay_policy_loan(self, loan_id: Optional[str] = None, amount: Optional[float] = None,
                          repayment_date: Optional[str] = None) -> dict:
        """Repay principal/interest on a policy loan.

        Args:
            loan_id: Loan identifier.
            amount: Repayment amount.
            repayment_date: ISO date of repayment.

        Returns:
            The updated loan and policy loan fields.
        """
        for p in self.config.policies.values():
            for loan in p.loans:
                if loan.loan_id == loan_id and loan.status == "active":
                    if not amount or amount <= 0:
                        return self._error("invalid_request", "amount must be positive.")
                    if amount > loan.outstanding_balance:
                        return self._error("invalid_request", "Repayment exceeds the outstanding loan balance.")
                    if repayment_date and not self._valid_date(repayment_date):
                        return self._error("invalid_request", f"repayment_date '{repayment_date}' is not a valid ISO calendar date.")
                    loan.outstanding_balance = round(loan.outstanding_balance - amount, 2)
                    if loan.outstanding_balance <= 0:
                        loan.outstanding_balance = 0.0
                        loan.status = "paid"
                    p.cash_value_loan_available = round(min(p.cash_value, p.cash_value_loan_available + amount), 2)
                    p.outstanding_loan_balance = round(sum(l.outstanding_balance for l in p.loans if l.status == "active"), 2)
                    self._transaction(p.policy_number, "loan_repayment", amount, repayment_date or self._now(),
                                      "Policy loan repayment")
                    p.updated_at = self.config.current_time
                    return {"loan_id": loan_id, "outstanding_balance": loan.outstanding_balance,
                            "status": loan.status,
                            "cash_value_loan_available": p.cash_value_loan_available}
        return self._error("loan_not_found", f"Loan {loan_id} does not exist.", type="not_found")

    @tool
    def request_surrender(self, policy_number: Optional[str] = None, type: Optional[str] = None,
                          requested_amount: Optional[float] = None,
                          request_date: Optional[str] = None) -> dict:
        """Open a surrender or partial-withdrawal request.

        Args:
            policy_number: Policy number.
            type: One of full_surrender/partial_withdrawal.
            requested_amount: For partial withdrawal, the amount requested.
            request_date: ISO date of request.

        Returns:
            The surrender request.
        """
        p = self.config.policies.get(policy_number)
        if p is None:
            return self._error("policy_not_found", f"Policy {policy_number} does not exist.", type="not_found")
        if type not in ("full_surrender", "partial_withdrawal"):
            return self._error("invalid_request", "type must be full_surrender or partial_withdrawal.", policy_number=policy_number)
        if p.status not in ("in_force", "in_grace"):
            return self._error("invalid_state", "Surrender requires an in-force policy.", type="invalid_state", policy_number=policy_number)
        if p.product_type == "term_life":
            return self._error("no_cash_value", "Term life policies have no cash value available for surrender.",
                               type="invalid_state", policy_number=policy_number)
        # Compute net cash surrender value into a copy; never mutate live state on a refusal.
        copy_p = p.model_copy(deep=True)
        self._recompute_values(copy_p)
        net = copy_p.net_cash_surrender_value
        if net <= 0:
            return self._error("no_cash_value", "Net cash surrender value is zero; surrender cannot proceed.",
                               type="invalid_state", policy_number=policy_number)
        if type == "partial_withdrawal":
            if requested_amount is None or requested_amount <= 0:
                return self._error("invalid_request", "requested_amount is required for partial withdrawal.", policy_number=policy_number)
            if requested_amount > net:
                return self._error("invalid_request", "Requested amount exceeds net cash surrender value.", policy_number=policy_number)
            net = requested_amount
        if requested_amount is not None and requested_amount < 0:
            return self._error("invalid_request", "requested_amount must be non-negative.", policy_number=policy_number)
        if request_date and not self._valid_date(request_date):
            return self._error("invalid_request", f"request_date '{request_date}' is not a valid ISO calendar date.", policy_number=policy_number)
        self.config.surrender_seq += 1
        sid = f"SUR-{self.config.surrender_seq:06d}"
        s = Surrender(surrender_id=sid, policy_number=policy_number, request_date=request_date or self._now(),
                      type=type, requested_amount=requested_amount if requested_amount is not None else 0.0,
                      net_paid_amount=net, status="pending")
        p.surrenders.append(s)
        p.updated_at = self.config.current_time
        return {"surrender_id": sid, "policy_number": policy_number, "type": type,
                "request_date": s.request_date, "net_paid_amount": net, "status": "pending"}

    @tool
    def process_surrender(self, surrender_id: Optional[str] = None,
                          processed_date: Optional[str] = None) -> dict:
        """Execute a pending surrender.

        Args:
            surrender_id: Surrender request identifier.
            processed_date: ISO processing date.

        Returns:
            The processed surrender and updated policy.
        """
        for p in self.config.policies.values():
            for s in p.surrenders:
                if s.surrender_id == surrender_id:
                    if s.status != "pending":
                        return self._error("surrender_not_pending",
                                           f"Surrender {surrender_id} is not in pending status.",
                                           type="invalid_state")
                    p_date = processed_date or self._now()
                    if not self._valid_date(p_date):
                        return self._error("invalid_request", f"processed_date '{p_date}' is not a valid ISO calendar date.", type="invalid_argument")
                    s.status = "processed"
                    s.processed_at = self._compose_ts(p_date)
                    if s.type == "full_surrender":
                        p.status = "surrendered"
                        p.status_reason = "Full surrender executed"
                        p.in_force_flag = False
                        p.cash_value = 0.0
                        p.cash_value_loan_available = 0.0
                        p.net_cash_surrender_value = 0.0
                        self._transaction(p.policy_number, "surrender", s.net_paid_amount, p_date,
                                          "Full surrender proceeds paid")
                    else:
                        p.cash_value = round(max(0.0, p.cash_value - s.net_paid_amount), 2)
                        self._recompute_values(p)
                        self._transaction(p.policy_number, "withdrawal", s.net_paid_amount, p_date,
                                          "Partial withdrawal paid")
                    p.updated_at = self.config.current_time
                    return {"surrender_id": s.surrender_id, "status": s.status,
                            "processed_at": s.processed_at, "net_paid_amount": s.net_paid_amount,
                            "policy_number": p.policy_number, "policy_status": p.status}
        return self._error("surrender_not_found", f"Surrender {surrender_id} does not exist.", type="not_found")

    @tool
    def advance_time(self, to_date: Optional[str] = None) -> dict:
        """Advance the simulated clock and apply date-driven policy transitions.

        Args:
            to_date: ISO date to advance the clock to (today or later).

        Returns:
            The new clock date and any date-driven transitions applied.
        """
        if not to_date:
            return self._error("invalid_request", "to_date is required.")
        try:
            self._parse(to_date)
        except ValueError:
            return self._error("invalid_request", f"to_date '{to_date}' is not a valid ISO date.")
        if to_date < self._now():
            return self._error("invalid_request", "to_date must be at or after the current simulated date.")
        self.config.current_time = self._compose_ts(to_date)
        changes = []
        for p in self.config.policies.values():
            if p.status == "free_look_pending" and p.free_look_end_date and to_date >= p.free_look_end_date:
                p.status = "in_force"
                p.status_reason = "Free-look window expired"
                p.in_force_flag = True
                p.updated_at = self.config.current_time
                self._transaction(p.policy_number, "policy_change", 0.0, to_date,
                                  "Free-look window expired; policy in force")
                changes.append({"policy_number": p.policy_number, "state": "free_look_expiry", "status": "in_force"})
            elif p.status == "in_force" and p.premium_due_date and to_date >= p.premium_due_date:
                p.status = "in_grace"
                p.grace_period_end = self._add_days(p.premium_due_date, self.config.profile.policy_windows.grace_days)
                p.status_reason = "Premium due unpaid; policy in grace period"
                p.updated_at = self.config.current_time
                self._transaction(p.policy_number, "policy_change", 0.0, to_date,
                                  "Premium due unpaid; policy placed in grace")
                changes.append({"policy_number": p.policy_number, "state": "grace_entry",
                                "status": "in_grace", "grace_period_end": p.grace_period_end})
        return {"now": self._now(), "current_time": self.config.current_time,
                "transitions": changes, "request_id": self._request_id()}

    @tool
    def foreclose_loan(self, loan_id: Optional[str] = None,
                       foreclosure_date: Optional[str] = None) -> dict:
        """Foreclose a policy whose outstanding loan reached net cash surrender value.

        Args:
            loan_id: Active loan identifier.
            foreclosure_date: ISO date of foreclosure.

        Returns:
            The foreclosed loan and updated policy.
        """
        for p in self.config.policies.values():
            for loan in p.loans:
                if loan.loan_id != loan_id:
                    continue
                if loan.status != "active":
                    return self._error("loan_not_active", f"Loan {loan_id} is not active.", type="invalid_state")
                fd = foreclosure_date or self._now()
                if not self._valid_date(fd):
                    return self._error("invalid_request", f"foreclosure_date '{fd}' is not a valid ISO calendar date.", type="invalid_argument")
                # Compute the net cash surrender value into a copy; never mutate live state on a refusal.
                copy_p = p.model_copy(deep=True)
                self._recompute_values(copy_p)
                net = round(copy_p.cash_value - copy_p.surrender_charge, 2)
                outstanding = round(sum(l.outstanding_balance for l in copy_p.loans if l.status == "active"), 2)
                if outstanding < net:
                    return self._error("loan_not_foreclosable",
                                       f"Loan {loan_id} outstanding balance {outstanding:.2f} is below net cash surrender value {net:.2f}; foreclosure is not available.",
                                       type="invalid_state")
                loan.status = "foreclosed"
                p.status = "terminated_date"
                p.status_reason = "Policy foreclosed; loan reached net cash surrender value"
                p.in_force_flag = False
                p.updated_at = self.config.current_time
                self._transaction(p.policy_number, "loan_foreclosure", round(p.outstanding_loan_balance, 2), fd,
                                  "Policy foreclosed because outstanding loan reached net cash surrender value")
                return {"loan_id": loan_id, "status": loan.status, "policy_number": p.policy_number,
                        "policy_status": p.status, "foreclosure_date": fd,
                        "outstanding_loan_balance": round(p.outstanding_loan_balance, 2), "updated_at": p.updated_at}
        return self._error("loan_not_found", f"Loan {loan_id} does not exist.", type="not_found")

    @tool
    def file_death_claim(self, policy_number: Optional[str] = None,
                         date_of_death: Optional[str] = None,
                         claimant_beneficiary_id: Optional[str] = None,
                         claimed_amount: Optional[float] = None) -> dict:
        """Open a death claim for a deceased insured.

        Args:
            policy_number: Policy number.
            date_of_death: ISO date of death.
            claimant_beneficiary_id: Beneficiary id claiming.
            claimed_amount: Amount claimed.

        Returns:
            The created claim.
        """
        p = self.config.policies.get(policy_number)
        if p is None:
            return self._error("policy_not_found", f"Policy {policy_number} does not exist.", type="not_found")
        if p.status not in ("in_force", "in_grace"):
            cutoff = p.reinstatement_cutoff_date or "n/a"
            return self._error("policy_not_in_force",
                               f"A death claim can only be filed on a policy in force or in grace; policy {policy_number} is {p.status} and its reinstatement cutoff {cutoff} has passed.",
                               type="invalid_state", policy_number=policy_number)
        if not date_of_death:
            return self._error("invalid_request", "date_of_death is required.", policy_number=policy_number)
        if not self._valid_date(date_of_death):
            return self._error("invalid_request", f"date_of_death '{date_of_death}' is not a valid ISO calendar date.", policy_number=policy_number)
        if date_of_death > self._now():
            return self._error("invalid_request",
                               f"date_of_death {date_of_death} is in the future (today is {self._now()}).",
                               policy_number=policy_number)
        if claimant_beneficiary_id not in [b.beneficiary_id for b in p.beneficiaries]:
            return self._error("beneficiary_not_found", f"Beneficiary {claimant_beneficiary_id} is not on policy {policy_number}.",
                               type="not_found", policy_number=policy_number)
        if not claimed_amount or claimed_amount <= 0:
            return self._error("invalid_request", "claimed_amount must be positive.", policy_number=policy_number)
        # mark insured deceased
        insured = self.config.customers.get(p.insured_customer_id)
        if insured and insured.status == "active":
            insured.status = "deceased"
            insured.updated_at = self.config.current_time
        win = self.config.profile.policy_windows
        self.config.claim_seq += 1
        cid = f"CLM-{self.config.claim_seq:06d}"
        ts = self.config.current_time
        ack_due = self._add_days(date_of_death, win.claim_acknowledge_days)
        inv_due = self._add_days(date_of_death, win.claim_investigation_days)
        c = Claim(claim_id=cid, claim_number=cid, policy_number=policy_number,
                  deceased_customer_id=p.insured_customer_id, date_of_death=date_of_death,
                  claimant_beneficiary_id=claimant_beneficiary_id, claimed_amount=claimed_amount,
                  status="received", acknowledge_due_date=ack_due, investigation_due_date=inv_due,
                  contestability_check="pending", suicide_check="pending",
                  interest_from_date=date_of_death, created_at=ts, updated_at=ts)
        self.config.claims[cid] = c
        return c.model_dump()

    @tool
    def submit_claim_document(self, claim_id: Optional[str] = None,
                              document_kind: Optional[str] = None,
                              received_date: Optional[str] = None,
                              note: Optional[str] = None) -> dict:
        """Attach a document to an open claim.

        Args:
            claim_id: Claim identifier.
            document_kind: One of death_certificate/.../other.
            received_date: ISO date received.
            note: Free-form note.

        Returns:
            The created document.
        """
        c = self.config.claims.get(claim_id)
        if c is None:
            return self._error("claim_not_found", f"Claim {claim_id} does not exist.", type="not_found")
        if c.status in ("paid", "closed"):
            return self._error("claim_closed", f"Claim {claim_id} is closed; documents can no longer be attached.",
                               type="invalid_state")
        if document_kind not in ("death_certificate", "proof_of_beneficiary_right", "proof_of_insured_identity", "policy", "assignment", "other"):
            return self._error("invalid_request", f"document_kind '{document_kind}' is invalid.")
        if received_date and not self._valid_date(received_date):
            return self._error("invalid_request", f"received_date '{received_date}' is not a valid ISO calendar date.")
        self.config.doc_seq += 1
        did = f"DOC-{self.config.doc_seq:06d}"
        doc = ClaimDocument(doc_id=did, claim_id=claim_id, document_kind=document_kind,
                            received_date=received_date or self._now(), status="received", note=note)
        c.documents.append(doc)
        if document_kind == "death_certificate":
            c.death_certificate_received = True
        if c.status in ("received", "acknowledged"):
            c.status = "investigating"
        c.updated_at = self.config.current_time
        return {"doc_id": did, "claim_id": claim_id, "document_kind": document_kind,
                "received_date": doc.received_date, "status": doc.status, "claim_status": c.status}

    @tool
    def verify_claim(self, claim_id: Optional[str] = None,
                     date_of_death_confirmed: Optional[str] = None,
                     verification_notes: Optional[str] = None) -> dict:
        """Verify the death certificate and run the checks.

        Args:
            claim_id: Claim identifier.
            date_of_death_confirmed: ISO date confirming date of death.
            verification_notes: Free-form verification notes.

        Returns:
            The updated claim.
        """
        c = self.config.claims.get(claim_id)
        if c is None:
            return self._error("claim_not_found", f"Claim {claim_id} does not exist.", type="not_found")
        has_cert = any(d.document_kind == "death_certificate" for d in c.documents)
        if not has_cert or not c.death_certificate_received:
            return self._error("death_certificate_missing",
                               "A verified death certificate is required before verification can proceed.",
                               type="invalid_state", claim_id=claim_id)
        p = self.config.policies.get(c.policy_number)
        if p is None:
            return self._error("policy_not_found", f"Policy {c.policy_number} does not exist.", type="not_found", claim_id=claim_id)
        # mark cert + beneficiary-right docs verified
        for d in c.documents:
            if d.document_kind in ("death_certificate", "proof_of_beneficiary_right"):
                d.status = "verified"
        # checks
        dod = date_of_death_confirmed or c.date_of_death
        c.contestability_check = "passed" if dod >= p.incontestability_end_date else "failed"
        suicide_end = self._suicide_end(p)
        c.suicide_check = "passed" if (suicide_end and dod >= suicide_end) else "failed"
        c.policy_check_passed = True  # claim was only filed while in force/grace
        insured = self.config.customers.get(c.deceased_customer_id)
        if insured:
            insured.status = "deceased"
            insured.updated_at = self.config.current_time
        c.status = "investigating"
        c.updated_at = self.config.current_time
        return {"claim_id": c.claim_id, "status": c.status,
                "death_certificate_received": c.death_certificate_received,
                "contestability_check": c.contestability_check, "suicide_check": c.suicide_check,
                "policy_check_passed": c.policy_check_passed,
                "documents": [d.model_dump() for d in c.documents], "updated_at": c.updated_at}

    @tool
    def adjudicate_claim(self, claim_id: Optional[str] = None, decision: Optional[str] = None,
                         decision_at: Optional[str] = None, denial_reason: Optional[str] = None,
                         citations: Optional[list] = None, admitted_amount: Optional[float] = None) -> dict:
        """Approve or deny a verified claim.

        Args:
            claim_id: Claim identifier.
            decision: One of approve/deny_contestability/deny_suicide_exclusion/deny_policy_not_in_force/deny_beneficiary_right.
            decision_at: ISO date of decision.
            denial_reason: Required for deny decisions.
            citations: List of statutory citations for deny.
            admitted_amount: Optional admitted amount.

        Returns:
            The adjudicated claim.
        """
        c = self.config.claims.get(claim_id)
        if c is None:
            return self._error("claim_not_found", f"Claim {claim_id} does not exist.", type="not_found")
        if c.status != "investigating":
            return self._error("claim_not_investigating", f"Claim {claim_id} is not in investigating status.",
                               type="invalid_state")
        if decision not in ("approve", "deny_contestability", "deny_suicide_exclusion",
                            "deny_policy_not_in_force", "deny_beneficiary_right"):
            return self._error("invalid_request", f"decision '{decision}' is invalid.")
        decision_at = decision_at or self._now()
        if not self._valid_date(decision_at):
            return self._error("invalid_request", f"decision_at '{decision_at}' is not a valid ISO calendar date.", claim_id=claim_id)
        p = self.config.policies.get(c.policy_number)
        win = self.config.profile.policy_windows
        if decision == "approve":
            if p is None:
                return self._error("policy_not_found", f"Policy {c.policy_number} does not exist.", type="not_found", claim_id=claim_id)
            # failed checks force a deny
            if c.contestability_check == "failed" or c.suicide_check == "failed":
                return self._error("claim_not_approvable",
                                   "Claim has a failed contestability or suicide check; it must be denied.",
                                   type="invalid_state", claim_id=claim_id)
            self._recompute_values(p)
            benefit = p.face_amount - p.outstanding_loan_balance - p.death_benefit_reduction
            if admitted_amount is not None:
                benefit = admitted_amount
            days = self._days_between(c.date_of_death, decision_at)
            interest = round(benefit * win.death_benefit_interest_rate * days / 365.0, 2)
            c.benefit_payable = round(benefit, 2)
            c.interest_payable = interest
            c.total_payable = round(c.benefit_payable + c.interest_payable, 2)
            c.status = "approved"
            c.decision_at = decision_at
            c.decision_due_date = self._add_days(decision_at, win.claim_payment_days)
            c.denial_reason = None
            c.denial_citations = []
            c.updated_at = self.config.current_time
            return c.model_dump()
        # deny decisions
        if not denial_reason:
            return self._error("invalid_request", "denial_reason is required for deny decisions.", claim_id=claim_id)
        c.status = "denied"
        c.decision_at = decision_at
        c.denial_reason = denial_reason
        c.denial_citations = list(citations or [])
        c.benefit_payable = admitted_amount if admitted_amount is not None else 0.0
        c.updated_at = self.config.current_time
        self._transaction(c.policy_number, "benefit_payment", 0.0, decision_at, f"Claim denied: {denial_reason}")
        return {"claim_id": c.claim_id, "status": c.status, "denial_reason": c.denial_reason,
                "denial_citations": c.denial_citations, "decision_at": c.decision_at,
                "updated_at": c.updated_at}

    @tool
    def pay_claim(self, claim_id: Optional[str] = None, payment_method: Optional[str] = None,
                  paid_at: Optional[str] = None, deliverable: bool = True) -> dict:
        """Pay an approved claim within the payment clock.

        Args:
            claim_id: Claim identifier.
            payment_method: One of check/electronic/other.
            paid_at: ISO date of payment.
            deliverable: Whether the benefit was deliverable.

        Returns:
            The paid claim.
        """
        c = self.config.claims.get(claim_id)
        if c is None:
            return self._error("claim_not_found", f"Claim {claim_id} does not exist.", type="not_found")
        if c.status != "approved":
            return self._error("claim_not_approved", f"Claim {claim_id} is not in approved status.",
                               type="invalid_state")
        if c.contestability_check == "failed" or c.suicide_check == "failed":
            return self._error("claim_not_payable", "A failed check prevents payment.", type="invalid_state", claim_id=claim_id)
        if not c.death_certificate_received:
            return self._error("death_certificate_missing", "A death certificate is required before payment.", type="invalid_state", claim_id=claim_id)
        p = self.config.policies.get(c.policy_number)
        if p is None:
            return self._error("policy_not_found", f"Policy {c.policy_number} does not exist.", type="not_found", claim_id=claim_id)
        paid_at = paid_at or self._now()
        if not self._valid_date(paid_at):
            return self._error("invalid_request", f"paid_at '{paid_at}' is not a valid ISO calendar date.", claim_id=claim_id)
        # recompute interest to payment date
        win = self.config.profile.policy_windows
        if paid_at > c.decision_at:
            days = self._days_between(c.date_of_death, paid_at)
            c.interest_payable = round(c.benefit_payable * win.death_benefit_interest_rate * days / 365.0, 2)
            c.total_payable = round(c.benefit_payable + c.interest_payable, 2)
        c.status = "paid"
        c.paid_at = self._compose_ts(paid_at)
        c.updated_at = self.config.current_time
        # mark claimant beneficiary paid
        for b in p.beneficiaries:
            if b.beneficiary_id == c.claimant_beneficiary_id:
                b.status = "paid"
                b.updated_at = self.config.current_time
        # policy to paid, reduce cash value
        p.status = "paid"
        p.status_reason = "Death benefit paid"
        p.in_force_flag = False
        p.cash_value = 0.0
        p.cash_value_loan_available = 0.0
        p.net_cash_surrender_value = 0.0
        if not deliverable:
            p.escheatable = True
            p.lapse_notice_sent_at = self.config.current_time
            c.state_filing_required = True
        p.updated_at = self.config.current_time
        self._transaction(c.policy_number, "benefit_payment", c.total_payable, paid_at,
                          f"Death benefit paid ({payment_method})")
        return {"claim_id": c.claim_id, "status": c.status, "paid_at": c.paid_at,
                "total_payable": c.total_payable, "benefit_payable": c.benefit_payable,
                "interest_payable": c.interest_payable, "policy_number": c.policy_number,
                "policy_status": p.status, "beneficiary_status": "paid",
                "escheatable": p.escheatable}

    @tool
    def list_claims(self, status: Optional[str] = None, policy_number: Optional[str] = None,
                    overdue_only: bool = False, limit: int = 20) -> dict:
        """Claim work/overdue queue by status, policy, or overdue flag.

        Args:
            status: Filter by claim status.
            policy_number: Filter by policy.
            overdue_only: Return only overdue claims.
            limit: Maximum rows.

        Returns:
            Claim summary records with derived clocks.
        """
        rows = []
        for c in self.config.claims.values():
            if status and c.status != status:
                continue
            if policy_number and c.policy_number != policy_number:
                continue
            if overdue_only and not self._claim_overdue(c):
                continue
            rows.append(self._claim_summary(c))
        rows.sort(key=lambda x: x["claim_id"])
        rows = rows[:limit]
        return {"data": rows, "has_more": False, "total_count": len(rows), "request_id": self._request_id()}

    @tool
    def get_claim(self, claim_id: Optional[str] = None) -> dict:
        """Read one claim with documents, checks, and computed values.

        Args:
            claim_id: Claim identifier.

        Returns:
            The full Claim aggregate.
        """
        c = self.config.claims.get(claim_id)
        if c is None:
            return self._error("claim_not_found", f"Claim {claim_id} does not exist.", type="not_found")
        # Recompute interest into a copy; never mutate live state on read.
        copy_c = c.model_copy(deep=True)
        if copy_c.status in ("approved", "payment_pending") and copy_c.interest_from_date:
            win = self.config.profile.policy_windows
            days = self._days_between(copy_c.interest_from_date, self._now())
            copy_c.interest_payable = round(copy_c.benefit_payable * win.death_benefit_interest_rate * days / 365.0, 2)
            copy_c.total_payable = round(copy_c.benefit_payable + copy_c.interest_payable, 2)
        d = copy_c.model_dump()
        d["payment_due_date"] = copy_c.decision_due_date
        return d

    @tool
    def list_policy_transactions(self, policy_number: Optional[str] = None,
                                 type: Optional[str] = None, from_date: Optional[str] = None,
                                 to_date: Optional[str] = None) -> dict:
        """Audit ledger for one policy.

        Args:
            policy_number: Policy number.
            type: Filter by transaction type.
            from_date: Earliest posted date.
            to_date: Latest posted date.

        Returns:
            The transaction ledger.
        """
        p = self.config.policies.get(policy_number)
        if p is None:
            return self._error("policy_not_found", f"Policy {policy_number} does not exist.", type="not_found")
        rows = []
        for t in p.transactions:
            if type and t.type != type:
                continue
            if from_date and t.posted_date < from_date:
                continue
            if to_date and t.posted_date > to_date:
                continue
            rows.append(t.model_dump())
        rows.sort(key=lambda x: x["posted_date"])
        return {"data": rows, "has_more": False, "total_count": len(rows), "request_id": self._request_id()}

    @tool
    def list_deadlines(self, kind: Optional[str] = None, subject_id: Optional[str] = None,
                       horizon_days: int = 365, include_overdue: bool = True) -> dict:
        """Derive the full dated-obligation inventory.

        Args:
            kind: Filter by deadline kind.
            subject_id: Filter by policy or claim id.
            horizon_days: Only return deadlines within this many days.
            include_overdue: Include overdue deadlines.

        Returns:
            Deadline list.
        """
        today = self._parse(self._now())
        all_deadlines = self._derive_deadlines()
        rows = []
        for d in all_deadlines:
            if kind and d["kind"] != kind:
                continue
            if subject_id and d["subject_id"] != subject_id:
                continue
            if not include_overdue and d["status"] == "overdue":
                continue
            due_d = self._parse(d["due_date"])
            if abs((due_d - today).days) > horizon_days:
                continue
            rows.append(d)
        rows.sort(key=lambda x: (x["due_date"], x["kind"]))
        return {"data": rows, "has_more": False, "total_count": len(rows), "request_id": self._request_id()}

    @tool
    def check_compliance(self, policy_number: Optional[str] = None,
                         claim_id: Optional[str] = None) -> dict:
        """Sweep the desk or one scope for violations.

        Args:
            policy_number: Scope to a single policy.
            claim_id: Scope to a single claim.

        Returns:
            A compliance report.
        """
        violations = []
        for d in self._derive_deadlines():
            if policy_number and d["subject_type"] == "policy" and d["subject_id"] != policy_number:
                continue
            if policy_number and d["subject_type"] == "claim":
                c = self.config.claims.get(d["subject_id"])
                if c and c.policy_number != policy_number:
                    continue
            if claim_id and d["subject_type"] == "claim" and d["subject_id"] != claim_id:
                continue
            if d["status"] == "overdue":
                violations.append({"kind": d["kind"], "subject_type": d["subject_type"],
                                   "subject_id": d["subject_id"], "due_date": d["due_date"],
                                   "days_overdue": -d["days_remaining"],
                                   "consequence": d["consequence"]})
        violations.sort(key=lambda x: (x["due_date"], x["kind"]))
        return {"compliant": len(violations) == 0, "violations": violations,
                "checked_at": self._now(), "request_id": self._request_id()}


TOOL_CLASS = LifeInsurancePolicyClaimsDesk