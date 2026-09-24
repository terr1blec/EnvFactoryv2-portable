"""
RemitDesk - Payer-side health claim adjudication and remittance platform.

Models the X12 837/835 claim lifecycle and HL7 FHIR R4 financial resources
(Claim, ClaimResponse, ExplanationOfBenefit, CoverageEligibilityResponse).

The environment accepts professional claims, runs front-end (277CA-style)
edits, applies hidden plan benefits, NCCI-style medical edits, fee schedules,
timely-filing and authorization gates, determines payment, creates 835-style
remittances, and manages appeals and external review.
"""

from datetime import date, timedelta
from typing import Dict, List, Optional

from pydantic import BaseModel, Field

from src.utils.decorator import tool


# ---------------------------------------------------------------------------
# Errors (HealthBridge-style conventions)
# ---------------------------------------------------------------------------
class NotFoundError(Exception):
    """Raised when a referenced entity does not exist."""


class InvalidParameterError(Exception):
    """Raised when a parameter is malformed or invalid."""


class InvalidStateError(Exception):
    """Raised when an operation cannot proceed from the current state."""


class ConflictError(Exception):
    """Raised on conflicting operations."""


class InvalidStateTransitionError(Exception):
    """Raised when a state transition is illegal."""


class AppealDeadlineExceededError(Exception):
    """Raised when an appeal is filed after its deadline."""


# ---------------------------------------------------------------------------
# Date helpers (deterministic; the only clock is state.current_time)
# ---------------------------------------------------------------------------
def _parse_date(value: str) -> date:
    return date.fromisoformat(value[:10])


# ---------------------------------------------------------------------------
# Database schema - Pydantic v2 models
# ---------------------------------------------------------------------------
class Member(BaseModel):
    """An insured person (FHIR Patient + Coverage subscriber)."""
    member_id: str = Field(..., description="Payer member identifier, prefix MBR-, immutable.")
    first_name: str = Field(..., min_length=1, max_length=100, description="Member first name, 1-100 characters.")
    last_name: str = Field(..., min_length=1, max_length=100, description="Member last name, 1-100 characters.")
    date_of_birth: str = Field(..., description="ISO date of birth, must be in the past; used by age-based edits.")
    gender: str = Field(default="unknown", pattern="^(male|female|other|unknown)$", description="male|female|other|unknown.")
    subscriber_id: str = Field(..., min_length=1, max_length=50, description="Insurance subscriber ID (X12 NM1 IL).")
    group_id: str = Field(default="", description="Employer/group number (X12 SBR / REF 2Y).")
    plan_id: str = Field(..., description="Reference to the member's Plan (FK).")
    network: str = Field(default="in-network", pattern="^(in-network|out-of-network)$", description="Network status.")
    coverage_start: str = Field(..., description="ISO date coverage begins; eligibility judged on date of service.")
    coverage_end: str = Field(..., description="ISO date coverage ends.")
    active: bool = Field(default=True, description="Whether the member is active.")
    created_at: str = Field(..., description="ISO timestamp when the member record was created.")


class Plan(BaseModel):
    """Benefit design contract (FHIR Coverage/Plan)."""
    plan_id: str = Field(..., description="Plan identifier, prefix PLN-, immutable.")
    plan_name: str = Field(..., description="Display name of the plan.")
    plan_type: str = Field(..., pattern="^(hmo|ppo|pos|epo|medicare|medicaid)$", description="Plan type.")
    deductible: float = Field(default=0.0, ge=0, description="Annual deductible in USD.")
    deductible_remaining: float = Field(default=0.0, ge=0, description="Remaining annual deductible accumulator.")
    out_of_pocket_max: float = Field(default=0.0, ge=0, description="Annual out-of-pocket maximum in USD.")
    oop_remaining: float = Field(default=0.0, ge=0, description="Remaining out-of-pocket accumulator.")
    coinsurance_rate: float = Field(default=0.0, ge=0, le=1, description="Member coinsurance rate after deductible.")
    copay_schedule: Dict[str, float] = Field(default_factory=dict, description="Service category to copay USD.")
    network_differential: float = Field(default=1.0, ge=0, description="Multiplier on coinsurance for out-of-network.")
    covered_categories: List[str] = Field(default_factory=list, description="Service categories covered by the plan.")
    requires_auth_categories: List[str] = Field(default_factory=list, description="Categories needing prior authorization.")
    timely_filing_days: int = Field(default=180, ge=90, le=365, description="Timely filing window in days (90-365).")
    appeal_days: int = Field(default=180, ge=60, le=180, description="Appeal filing window in days (60-180).")
    allow_secondary: bool = Field(default=True, description="Whether coordination-of-benefits claims are accepted.")
    active: bool = Field(default=True, description="Whether the plan is active.")


class Provider(BaseModel):
    """Billing/rendering provider (FHIR Practitioner/Organization; X12 NM1 85)."""
    provider_id: str = Field(..., description="Provider identifier, prefix PRV-, immutable.")
    provider_name: str = Field(..., description="Provider or practice display name.")
    npi: str = Field(..., pattern=r"^\d{10}$", description="National Provider Identifier, exactly 10 digits.")
    taxonomy: str = Field(..., description="CMS healthcare provider taxonomy code.")
    contract: str = Field(..., pattern="^(participating|non-participating)$", description="Network contract status.")
    allowed_schedule: Dict[str, float] = Field(default_factory=dict, description="Procedure code to contracted allowed USD.")
    active: bool = Field(default=True, description="Whether the provider is active.")


class Claim(BaseModel):
    """The provider's request for reimbursement (FHIR Claim; X12 837 claim)."""
    claim_id: str = Field(..., description="Payer claim control number, prefix CLM-.")
    patient_control_number: str = Field(..., description="Provider's claim number (X12 CLM01).")
    member_id: str = Field(..., description="Reference to the Member.")
    provider_id: str = Field(..., description="Reference to the billing Provider.")
    plan_id: str = Field(..., description="Reference to the Plan under which benefits are adjudicated.")
    claim_type: str = Field(default="professional", pattern="^(professional|institutional)$", description="professional|institutional.")
    frequency_code: int = Field(default=1, ge=1, le=8, description="1 original, 7 replacement, 8 void.")
    received_date: str = Field(..., description="ISO date of claim receipt.")
    service_date: str = Field(..., description="ISO date of service.")
    service_end_date: str = Field(..., description="ISO end date of service, on or after service_date.")
    place_of_service: str = Field(default="11", description="Place-of-service code.")
    diagnosis_codes: List[str] = Field(default_factory=list, description="ICD-10-CM diagnosis codes (X12 HI).")
    prior_auth_ref: Optional[str] = Field(default=None, description="Optional prior authorization reference.")
    status: str = Field(default="received", description="Claim lifecycle status.")
    total_billed: float = Field(default=0.0, ge=0, description="Sum of line billed amounts.")
    cob_primary_paid: float = Field(default=0.0, ge=0, description="Amount paid by a primary payer for secondary claims.")
    denial_notice_date: Optional[str] = Field(default=None, description="ISO date of denial notice; starts appeal clock.")
    last_adjudication_id: Optional[str] = Field(default=None, description="Latest Adjudication reference.")
    created_at: str = Field(..., description="ISO timestamp when the claim was created.")
    updated_at: str = Field(..., description="ISO timestamp of last change.")


class Adjustment(BaseModel):
    """X12 835 CAS adjustment."""
    group_code: str = Field(..., description="CAS group code (CO/PR/OA/CR).")
    reason_code: str = Field(..., description="CARC reason code without the group prefix.")
    amount: float = Field(default=0.0, description="Adjustment amount in USD.")


class ClaimLineItem(BaseModel):
    """One service line (X12 837 SV1/LX; FHIR Claim.item)."""
    line_id: str = Field(..., description="Line identifier, prefix LIN-, immutable.")
    claim_id: str = Field(..., description="Reference to the parent Claim.")
    line_number: int = Field(..., ge=1, description="1-based service line number.")
    procedure_code: str = Field(..., description="CPT/HCPCS procedure code.")
    modifiers: List[str] = Field(default_factory=list, description="CPT/HCPCS modifiers (0-4).")
    quantity: int = Field(default=1, ge=1, description="Quantity of the service.")
    unit_price: float = Field(default=0.0, ge=0, description="Provider-charged unit price in USD.")
    billed_amount: float = Field(default=0.0, ge=0, description="quantity * unit_price.")
    allowed_amount: Optional[float] = Field(default=None, ge=0, description="Contracted allowed amount; set at adjudication.")
    paid_amount: Optional[float] = Field(default=None, ge=0, description="Payer payment amount; set at adjudication.")
    patient_responsibility: Optional[float] = Field(default=None, ge=0, description="Member cost-share; set at adjudication.")
    line_status: str = Field(default="pending", description="pending|paid|denied|bundled|reduced.")
    adjustments: List[Adjustment] = Field(default_factory=list, description="X12 835 CAS adjustments.")
    remark_codes: List[str] = Field(default_factory=list, description="RARC strings (835 LQ HE).")


class LineAdjudication(BaseModel):
    """Line-level ClaimResponse adjudication entry."""
    category: str = Field(..., description="Adjudication category (submitted, eligible, deductible, coinsurance, copay, benefit, denied).")
    amount: float = Field(default=0.0, description="Amount in USD.")
    reason_code: Optional[str] = Field(default=None, description="CARC reason code when applicable.")
    group_code: Optional[str] = Field(default=None, description="Adjustment group code when applicable.")


class ItemResult(BaseModel):
    """FHIR ClaimResponse.item with line adjudication entries."""
    itemSequence: int = Field(..., ge=1, description="1-based line number.")
    adjudication: List[LineAdjudication] = Field(default_factory=list, description="Line-level adjudication entries.")


class TotalEntry(BaseModel):
    """FHIR ClaimResponse.total entry."""
    category: str = Field(..., description="Total category (submitted, eligible, deductible, coinsurance, copay, benefit).")
    amount: float = Field(default=0.0, description="Amount in USD.")


class PaymentDetail(BaseModel):
    """FHIR ClaimResponse.payment."""
    type: str = Field(..., description="Payment type (paid, partial, denied, predetermination).")
    amount: float = Field(default=0.0, description="Payment amount in USD.")
    date: Optional[str] = Field(default=None, description="ISO payment date.")
    identifier: Optional[str] = Field(default=None, description="Payment identifier.")


class ProcessNote(BaseModel):
    """FHIR ClaimResponse.processNote."""
    number: int = Field(..., ge=1, description="Note number.")
    type: str = Field(default="display", description="Note type.")
    text: str = Field(..., description="Note text.")


class ErrorEntry(BaseModel):
    """FHIR ClaimResponse.error."""
    line_number: Optional[int] = Field(default=None, description="Line number when line-level.")
    code: str = Field(..., description="Adjustment/error code.")


class Adjudication(BaseModel):
    """The payer's decision record (FHIR ClaimResponse)."""
    adjudication_id: str = Field(..., description="Adjudication identifier, prefix ADJ-, immutable.")
    claim_id: str = Field(..., description="Reference to the Claim being adjudicated.")
    status: str = Field(default="active", description="FHIR ClaimResponse.status.")
    outcome: str = Field(default="complete", description="FHIR ClaimResponse.outcome.")
    disposition: str = Field(default="", description="Human-readable decision message.")
    use: str = Field(default="claim", description="claim|predetermination|preauthorization.")
    created: str = Field(..., description="ISO timestamp when adjudication was created.")
    total_billed: float = Field(default=0.0, ge=0, description="Total billed.")
    total_allowed: float = Field(default=0.0, ge=0, description="Total allowed after pricing and reductions.")
    total_paid: float = Field(default=0.0, ge=0, description="Total payer benefit payable.")
    total_patient_responsibility: float = Field(default=0.0, ge=0, description="Total member cost-share.")
    totals: List[TotalEntry] = Field(default_factory=list, description="Total breakdown.")
    payment: PaymentDetail = Field(default_factory=lambda: PaymentDetail(type="none", amount=0.0), description="Payment detail.")
    process_notes: List[ProcessNote] = Field(default_factory=list, description="Process notes.")
    errors: List[ErrorEntry] = Field(default_factory=list, description="Line errors.")
    items: List[ItemResult] = Field(default_factory=list, description="Line-level adjudication results.")


class ServiceLinePayment(BaseModel):
    """X12 835 SVC line detail."""
    line_number: int = Field(..., ge=1, description="Line number.")
    procedure_code: str = Field(..., description="CPT/HCPCS code.")
    charge_amount: float = Field(default=0.0, description="Charged amount.")
    paid_amount: float = Field(default=0.0, description="Paid amount.")


class ClaimPayment(BaseModel):
    """X12 835 CLP claim-level entry."""
    patient_control_number: str = Field(..., description="CLP01 patient control number.")
    claim_status_code: str = Field(..., description="CLP02 claim status code.")
    charge_amount: float = Field(default=0.0, description="CLP03 charged amount.")
    payment_amount: float = Field(default=0.0, description="CLP04 paid amount.")
    patient_responsibility: float = Field(default=0.0, description="Member responsibility.")
    claim_pica: str = Field(default="MC", description="CLP05/06 filing indicator.")
    claim_fica: str = Field(default="", description="CLP07 payer claim control number.")
    service_lines: List[ServiceLinePayment] = Field(default_factory=list, description="SVC line details.")
    adjustments: List[Adjustment] = Field(default_factory=list, description="CAS adjustments.")
    remark_codes: List[str] = Field(default_factory=list, description="LQ HE remark codes.")


class Remittance(BaseModel):
    """Provider-facing payment/denial advice (X12 835)."""
    remit_id: str = Field(..., description="Remittance identifier, prefix RMT-, immutable.")
    provider_id: str = Field(..., description="Reference to the Provider receiving the remittance.")
    payment_method: str = Field(default="EFT", pattern="^(EFT|check)$", description="BPR01 payment method.")
    payment_amount: float = Field(default=0.0, description="BPR02 total payment.")
    check_or_trace_number: str = Field(default="", description="TRN02 trace/check number.")
    payment_date: str = Field(..., description="ISO payment date.")
    claim_payments: List[ClaimPayment] = Field(default_factory=list, description="CLP claim entries.")


class Appeal(BaseModel):
    """Post-determination dispute."""
    appeal_id: str = Field(..., description="Appeal identifier, prefix APL-, immutable.")
    claim_id: str = Field(..., description="Reference to the denied Claim.")
    filed_date: str = Field(..., description="ISO date the appeal was filed.")
    appeal_deadline: str = Field(..., description="ISO date = denial_notice_date + Plan.appeal_days.")
    type: str = Field(default="internal", pattern="^(internal|external)$", description="internal|external.")
    status: str = Field(default="filed", description="filed|under_review|upheld|partially_reversed|reversed|deemed_exhausted.")
    grounds: str = Field(..., description="coding_error|medical_necessity|timely_filing_proof|benefit_coverage.")
    decision_date: Optional[str] = Field(default=None, description="ISO date of decision.")
    expedited: bool = Field(default=False, description="Whether the 72-hour expedited track applies.")


class PriorAuthorization(BaseModel):
    """Coverage authorization for auth-required services (FHIR Claim use=preauthorization)."""
    pa_id: str = Field(..., description="Prior authorization identifier, prefix PA-, immutable.")
    member_id: str = Field(..., description="Reference to the member covered by the authorization.")
    provider_id: str = Field(..., description="Reference to the provider who requested it.")
    service_codes: List[str] = Field(default_factory=list, description="CPT/HCPCS codes authorized.")
    status: str = Field(default="approved", description="approved|denied|pended|expired.")
    decision_date: str = Field(..., description="ISO date of the authorization decision.")
    valid_from: str = Field(..., description="ISO date the authorization becomes valid.")
    valid_to: str = Field(..., description="ISO date the authorization expires.")


class Procedure(BaseModel):
    """Procedure catalog entry (CPT/HCPCS)."""
    code: str = Field(..., description="CPT/HCPCS code.")
    name: str = Field(..., description="Procedure name.")
    category: str = Field(..., description="Service category.")
    add_on: bool = Field(default=False, description="Whether the code is an add-on.")
    base_of: Optional[str] = Field(default=None, description="Base code required for add-ons.")
    age_min: Optional[int] = Field(default=None, ge=0, description="Minimum member age.")
    age_max: Optional[int] = Field(default=None, ge=0, description="Maximum member age.")
    gender: Optional[str] = Field(default=None, description="Gender restriction.")
    qty_per_dos: int = Field(default=1, ge=1, description="Maximum quantity per date of service (MUE).")
    global_period: int = Field(default=0, ge=0, description="Global surgery period in days.")
    requires_diagnosis: bool = Field(default=True, description="Whether a diagnosis is required.")


class Diagnosis(BaseModel):
    """ICD-10-CM diagnosis catalog entry."""
    code: str = Field(..., description="ICD-10-CM code.")
    name: str = Field(..., description="Diagnosis name.")
    valid_from: str = Field(default="2020-01-01", description="ISO validity start.")
    valid_to: str = Field(default="2030-12-31", description="ISO validity end.")


class CARC(BaseModel):
    """Claim Adjustment Reason Code reference."""
    code: str = Field(..., description="Full CARC code, e.g. CO-18.")
    group: str = Field(..., description="Adjustment group code.")
    text: str = Field(..., description="Code description.")


class RARC(BaseModel):
    """Remittance Advice Remark Code reference."""
    code: str = Field(..., description="RARC code.")
    text: str = Field(..., description="Code description.")


class BundlePair(BaseModel):
    """NCCI-style bundling pair."""
    component: str = Field(..., description="Component code that is bundled into the base.")
    base: str = Field(..., description="Base code whose allowance includes the component.")
    description: str = Field(default="", description="Human description.")


class MutuallyExclusivePair(BaseModel):
    """Mutually exclusive procedure code pair."""
    code_a: str = Field(..., description="First code.")
    code_b: str = Field(..., description="Second code.")
    description: str = Field(default="", description="Human description.")


class MedicalNecessityGate(BaseModel):
    """Hidden medical-necessity diagnosis gate."""
    procedure: str = Field(..., description="Procedure code gated.")
    trigger_diagnosis: str = Field(..., description="Trigger diagnosis code.")
    red_flag_diagnoses: List[str] = Field(default_factory=list, description="Diagnoses that allow the service.")
    reason_code: str = Field(default="CO-50", description="CARC denial code.")
    description: str = Field(default="", description="Human description.")


class DocRequest(BaseModel):
    """Pending X12 PWK documentation request."""
    claim_id: str = Field(..., description="Claim identifier.")
    requested_documents: List[str] = Field(default_factory=list, description="Requested documents.")
    due_days: int = Field(default=7, description="7 fax or 10 mail.")
    due_date: str = Field(..., description="ISO due date.")
    return_method: str = Field(default="fax", description="fax or mail.")
    supplied: List[str] = Field(default_factory=list, description="Documents actually supplied.")
    satisfied: bool = Field(default=False, description="Whether the request is satisfied.")


class EditLogEntry(BaseModel):
    """One adjudication edit check result."""
    edit_name: str = Field(..., description="Edit name.")
    line_number: Optional[int] = Field(default=None, description="Line number when line-level.")
    result: str = Field(..., pattern="^(pass|flag)$", description="pass or flag.")
    reason_code: Optional[str] = Field(default=None, description="CARC code when flagged.")
    description: str = Field(default="", description="Human description.")


class PaymentReversal(BaseModel):
    """Recorded 835 payment reversal (status 22/29)."""
    claim_id: str = Field(..., description="Claim identifier.")
    amount: float = Field(default=0.0, description="Reversal amount.")
    status_code: str = Field(..., description="835 claim status code, 22 or 29.")
    date: str = Field(..., description="ISO date.")
    reason: Optional[str] = Field(default=None, description="Reason for reversal.")
    remitted: bool = Field(default=False, description="Whether included in a remittance.")


# ---------------------------------------------------------------------------
# Seed data factories
# ---------------------------------------------------------------------------
def _default_counters() -> Dict[str, int]:
    return {
        "claim": 1041,
        "line": 1041,
        "adjudication": 203,
        "remittance": 0,
        "appeal": 6,
        "pa": 4,
        "member": 1010,
        "plan": 5,
        "provider": 5,
    }


def _default_plans() -> Dict[str, Plan]:
    plans = {}
    plans["PLN-01"] = Plan(
        plan_id="PLN-01", plan_name="Cascadia Bronze HMO", plan_type="hmo",
        deductible=6000.0, deductible_remaining=6000.0, out_of_pocket_max=8700.0, oop_remaining=8700.0,
        coinsurance_rate=0.30,
        copay_schedule={"office_visit": 40.0, "specialist": 70.0, "urgent_care": 90.0, "emergency": 400.0},
        network_differential=1.5,
        covered_categories=["office_visit", "preventive", "lab", "imaging", "surgery", "emergency", "inpatient"],
        requires_auth_categories=["imaging", "surgery"],
        timely_filing_days=90, appeal_days=180, allow_secondary=True, active=True,
    )
    plans["PLN-02"] = Plan(
        plan_id="PLN-02", plan_name="Cascadia Silver PPO", plan_type="ppo",
        deductible=2000.0, deductible_remaining=2000.0, out_of_pocket_max=6000.0, oop_remaining=6000.0,
        coinsurance_rate=0.20,
        copay_schedule={"office_visit": 30.0, "specialist": 60.0, "urgent_care": 75.0, "emergency": 300.0},
        network_differential=1.5,
        covered_categories=["office_visit", "preventive", "lab", "imaging", "surgery", "emergency", "inpatient"],
        requires_auth_categories=["imaging", "surgery"],
        timely_filing_days=180, appeal_days=180, allow_secondary=True, active=True,
    )
    plans["PLN-03"] = Plan(
        plan_id="PLN-03", plan_name="Cascadia Gold PPO", plan_type="ppo",
        deductible=1000.0, deductible_remaining=1000.0, out_of_pocket_max=4000.0, oop_remaining=4000.0,
        coinsurance_rate=0.10,
        copay_schedule={"office_visit": 20.0, "specialist": 45.0, "urgent_care": 60.0, "emergency": 250.0},
        network_differential=1.5,
        covered_categories=["office_visit", "preventive", "lab", "imaging", "surgery", "emergency", "inpatient"],
        requires_auth_categories=["surgery"],
        timely_filing_days=365, appeal_days=180, allow_secondary=True, active=True,
    )
    plans["PLN-04"] = Plan(
        plan_id="PLN-04", plan_name="Meridian Plus", plan_type="epo",
        deductible=3000.0, deductible_remaining=3000.0, out_of_pocket_max=6500.0, oop_remaining=6500.0,
        coinsurance_rate=0.25,
        copay_schedule={"office_visit": 35.0, "specialist": 65.0, "urgent_care": 80.0, "emergency": 350.0},
        network_differential=1.5,
        covered_categories=["office_visit", "preventive", "lab", "imaging", "surgery", "emergency"],
        requires_auth_categories=["imaging", "surgery"],
        timely_filing_days=90, appeal_days=90, allow_secondary=False, active=True,
    )
    plans["PLN-05"] = Plan(
        plan_id="PLN-05", plan_name="Coastal Medicare", plan_type="medicare",
        deductible=0.0, deductible_remaining=0.0, out_of_pocket_max=5000.0, oop_remaining=5000.0,
        coinsurance_rate=0.20,
        copay_schedule={"office_visit": 0.0, "specialist": 0.0, "urgent_care": 50.0, "emergency": 200.0},
        network_differential=1.0,
        covered_categories=["office_visit", "preventive", "lab", "imaging", "surgery", "emergency", "inpatient"],
        requires_auth_categories=["surgery"],
        timely_filing_days=365, appeal_days=60, allow_secondary=False, active=True,
    )
    return plans


def _default_providers() -> Dict[str, Provider]:
    allowed_family = {
        "99213": 75.0, "99214": 110.0, "99203": 100.0,
        "93000": 25.0, "36415": 3.0, "81001": 8.0, "20610": 60.0,
    }
    providers = {
        "PRV-01": Provider(provider_id="PRV-01", provider_name="Lakeside Family Practice",
                           npi="1000000001", taxonomy="207Q00000X", contract="participating",
                           allowed_schedule=allowed_family, active=True),
        "PRV-02": Provider(provider_id="PRV-02", provider_name="Northgate Cardiology",
                           npi="1000000002", taxonomy="207RC0000X", contract="participating",
                           allowed_schedule=allowed_family, active=True),
        "PRV-03": Provider(provider_id="PRV-03", provider_name="Harbor Imaging",
                           npi="1000000003", taxonomy="2085R0202X", contract="participating",
                           allowed_schedule={"93000": 25.0, "36415": 3.0}, active=True),
        "PRV-04": Provider(provider_id="PRV-04", provider_name="Summit Orthopedics",
                           npi="1000000004", taxonomy="207X00000X", contract="non-participating",
                           allowed_schedule={"99213": 52.0, "99214": 77.0, "99203": 70.0, "20610": 42.0},
                           active=True),
        "PRV-05": Provider(provider_id="PRV-05", provider_name="Bayview Urgent Care",
                           npi="1000000005", taxonomy="207Q00000X", contract="participating",
                           allowed_schedule={"99213": 75.0, "99214": 110.0, "99203": 100.0}, active=True),
    }
    return providers


def _default_members() -> Dict[str, Member]:
    def m(mid, fn, ln, dob, gender, sub, group, plan, network, start, end, active=True):
        return Member(member_id=mid, first_name=fn, last_name=ln, date_of_birth=dob, gender=gender,
                      subscriber_id=sub, group_id=group, plan_id=plan, network=network,
                      coverage_start=start, coverage_end=end, active=active,
                      created_at="2025-12-01T00:00:00Z")
    return {
        "MBR-1001": m("MBR-1001", "Alice", "Johnson", "1985-06-15", "female", "SUB-1001", "GRP-001", "PLN-02", "in-network", "2026-01-01", "2026-12-31"),
        "MBR-1002": m("MBR-1002", "Bob", "Smith", "1978-03-22", "male", "SUB-1002", "GRP-001", "PLN-01", "in-network", "2026-01-01", "2026-12-31"),
        "MBR-1003": m("MBR-1003", "Carol", "Martinez", "1992-11-02", "female", "SUB-1003", "GRP-002", "PLN-03", "in-network", "2026-01-01", "2026-12-31"),
        "MBR-1004": m("MBR-1004", "David", "Lee", "1965-09-10", "male", "SUB-1004", "GRP-001", "PLN-02", "out-of-network", "2026-01-01", "2026-12-31"),
        "MBR-1005": m("MBR-1005", "Emily", "Davis", "2001-04-25", "female", "SUB-1005", "GRP-003", "PLN-04", "in-network", "2026-02-01", "2026-12-31"),
        "MBR-1006": m("MBR-1006", "Frank", "Wilson", "1952-12-01", "male", "SUB-1006", "GRP-004", "PLN-05", "in-network", "2026-01-01", "2026-12-31"),
        "MBR-1007": m("MBR-1007", "Grace", "Brown", "1979-07-08", "female", "SUB-1007", "GRP-001", "PLN-02", "in-network", "2026-01-01", "2026-12-31"),
        "MBR-1008": m("MBR-1008", "Henry", "Taylor", "1990-01-15", "male", "SUB-1008", "GRP-001", "PLN-02", "in-network", "2026-01-01", "2026-02-28"),
        "MBR-1009": m("MBR-1009", "Irene", "Clark", "1988-05-20", "female", "SUB-1009", "GRP-001", "PLN-02", "in-network", "2026-01-01", "2026-12-31", active=False),
        "MBR-1010": m("MBR-1010", "Liam", "Brown", "2015-03-10", "male", "SUB-1010", "GRP-001", "PLN-02", "in-network", "2026-01-01", "2026-12-31"),
    }


def _default_prior_auths() -> Dict[str, PriorAuthorization]:
    return {
        "PA-1": PriorAuthorization(pa_id="PA-1", member_id="MBR-1001", provider_id="PRV-01",
                                   service_codes=["72148"], status="approved",
                                   decision_date="2026-01-05", valid_from="2026-01-01", valid_to="2026-12-31"),
        "PA-2": PriorAuthorization(pa_id="PA-2", member_id="MBR-1003", provider_id="PRV-03",
                                   service_codes=["93000"], status="approved",
                                   decision_date="2026-01-10", valid_from="2026-01-01", valid_to="2026-12-31"),
        "PA-3": PriorAuthorization(pa_id="PA-3", member_id="MBR-1002", provider_id="PRV-01",
                                   service_codes=["20610"], status="approved",
                                   decision_date="2026-01-15", valid_from="2026-01-01", valid_to="2026-12-31"),
        "PA-4": PriorAuthorization(pa_id="PA-4", member_id="MBR-1005", provider_id="PRV-04",
                                   service_codes=["29881"], status="approved",
                                   decision_date="2026-01-20", valid_from="2026-02-01", valid_to="2026-06-30"),
    }


def _default_procedures() -> Dict[str, Procedure]:
    def p(code, name, category, add_on=False, base_of=None, age_min=None, age_max=None,
          gender=None, qty_per_dos=1, global_period=0):
        return Procedure(code=code, name=name, category=category, add_on=add_on, base_of=base_of,
                         age_min=age_min, age_max=age_max, gender=gender,
                         qty_per_dos=qty_per_dos, global_period=global_period)
    procs = {
        "99213": p("99213", "Office visit, est. level 3", "office_visit"),
        "99214": p("99214", "Office visit, est. level 4", "office_visit"),
        "99203": p("99203", "Office visit, new level 3", "office_visit"),
        "99211": p("99211", "Office visit, nurse level 1", "office_visit"),
        "99285": p("99285", "ER visit, level 5", "emergency"),
        "93000": p("93000", "ECG, complete", "imaging"),
        "93005": p("93005", "ECG, tracing only", "imaging", add_on=True, base_of="93000"),
        "36415": p("36415", "Venipuncture", "lab"),
        "81001": p("81001", "Urinalysis, automated w/scope", "lab"),
        "81002": p("81002", "Urinalysis, automated w/o scope", "lab", add_on=True, base_of="81001"),
        "20610": p("20610", "Joint injection", "surgery", age_min=18),
        "12002": p("12002", "Wound repair 2.6-7.5cm", "surgery", global_period=10),
        "12001": p("12001", "Wound repair 2.5cm or less", "surgery"),
        "99238": p("99238", "Hospital discharge day", "inpatient"),
        "99291": p("99291", "Critical care, first hour", "emergency"),
        "99232": p("99232", "Subsequent hospital care", "inpatient"),
        "96372": p("96372", "Therapeutic injection", "surgery"),
        "72148": p("72148", "MRI lumbar spine", "imaging"),
        "70450": p("70450", "CT head without contrast", "imaging"),
        "29881": p("29881", "Knee arthroscopy", "surgery", global_period=90),
        "76856": p("76856", "Pelvic ultrasound", "imaging", gender="female"),
    }
    return procs


def _default_diagnoses() -> Dict[str, Diagnosis]:
    def d(code, name):
        return Diagnosis(code=code, name=name)
    diags = {
        "E11.9": d("E11.9", "Type 2 diabetes"),
        "I10": d("I10", "Hypertension"),
        "J06.9": d("J06.9", "Acute URI"),
        "M54.5": d("M54.5", "Low back pain"),
        "R10.9": d("R10.9", "Abdominal pain"),
        "N39.0": d("N39.0", "UTI"),
        "M25.50": d("M25.50", "Joint pain"),
        "G43.909": d("G43.909", "Migraine"),
        "R51": d("R51", "Headache"),
        "J45.909": d("J45.909", "Asthma"),
        "F41.9": d("F41.9", "Anxiety"),
        "R05": d("R05", "Cough"),
        "M17.9": d("M17.9", "Knee osteoarthritis"),
        "I20.9": d("I20.9", "Angina"),
        "R07.9": d("R07.9", "Chest pain"),
        "K21.9": d("K21.9", "GERD"),
        "H10.9": d("H10.9", "Conjunctivitis"),
        "L20.9": d("L20.9", "Atopic dermatitis"),
        "S33.5": d("S33.5", "Sprain of lumbar spine"),
    }
    return diags


def _default_carcs() -> Dict[str, CARC]:
    def c(code, group, text):
        return CARC(code=code, group=group, text=text)
    return {
        "PR-1": c("PR-1", "PR", "Deductible amount"),
        "PR-2": c("PR-2", "PR", "Coinsurance amount"),
        "PR-3": c("PR-3", "PR", "Co-payment amount"),
        "CO-4": c("CO-4", "CO", "Procedure code inconsistent with modifier used / modifier required"),
        "CO-16": c("CO-16", "CO", "Claim/service lacks information needed for adjudication"),
        "CO-18": c("CO-18", "CO", "Exact duplicate claim/service"),
        "CO-23": c("CO-23", "CO", "Impact of prior payer(s) adjudication (COB)"),
        "CO-29": c("CO-29", "CO", "Time limit for filing has expired"),
        "CO-31": c("CO-31", "CO", "Patient cannot be identified as insured / eligibility failure"),
        "CO-45": c("CO-45", "CO", "Charge exceeds fee schedule/maximum allowable or contracted fee arrangement"),
        "CO-50": c("CO-50", "CO", "These are non-covered services because not deemed a medical necessity"),
        "CO-59": c("CO-59", "CO", "Processed based on multiple or concurrent procedure rules"),
        "CO-96": c("CO-96", "CO", "Non-covered charge(s)"),
        "CO-97": c("CO-97", "CO", "Payment included in the allowance for another service/procedure (bundling)"),
        "CO-109": c("CO-109", "CO", "Claim/service not covered by this payer/contractor - send to correct payer"),
        "CO-119": c("CO-119", "CO", "Benefit maximum for this period reached"),
        "CO-204": c("CO-204", "CO", "This service/equipment/drug not covered under patient's benefit plan"),
        "OA-23": c("OA-23", "OA", "Mutually exclusive procedure codes"),
        "OA-252": c("OA-252", "OA", "Sample denial adjustment (OA group)"),
        "CR-1": c("CR-1", "CR", "Correction to a prior claim payment/reversal"),
    }


def _default_rarcs() -> Dict[str, RARC]:
    def r(code, text):
        return RARC(code=code, text=text)
    return {
        "M50": r("M50", "Missing/incomplete/invalid medical records"),
        "M51": r("M51", "Missing/incomplete/invalid informed consent"),
        "M129": r("M129", "Missing treating physician signature"),
        "N30": r("N30", "Member ID and name do not match"),
        "N432": r("N432", "Missing prior authorization"),
        "M143": r("M143", "Services related to hospital-acquired condition not covered"),
        "M117": r("M117", "Not covered unless submitted by electronic claim"),
        "MA44": r("MA44", "No appeal rights"),
        "N386": r("N386", "Decision based on documentation review"),
    }


def _default_bundle_pairs() -> List[BundlePair]:
    return [
        BundlePair(component="93005", base="93000", description="ECG tracing bundled into complete ECG"),
        BundlePair(component="81002", base="81001", description="Urinalysis without scope bundled into urinalysis with scope"),
        BundlePair(component="99211", base="99213", description="Nurse visit bundled into E&M service"),
        BundlePair(component="96372", base="20610", description="Therapeutic injection integral to joint injection"),
        BundlePair(component="36415", base="99213", description="Venipuncture included in the allowance for the E&M service"),
    ]


def _default_me_pairs() -> List[MutuallyExclusivePair]:
    return [
        MutuallyExclusivePair(code_a="12002", code_b="12001", description="Two wound-repair tiers are mutually exclusive"),
        MutuallyExclusivePair(code_a="99291", code_b="99232", description="Critical care vs subsequent hospital care are mutually exclusive"),
    ]


def _default_gates() -> List[MedicalNecessityGate]:
    return [
        MedicalNecessityGate(procedure="72148", trigger_diagnosis="M54.5",
                             red_flag_diagnoses=["S33.5", "M17.9"],
                             description="Imaging for low back pain without red-flag diagnosis"),
        MedicalNecessityGate(procedure="70450", trigger_diagnosis="R51",
                             red_flag_diagnoses=["I10", "G43.909"],
                             description="CT head for headache without red-flag diagnosis"),
    ]


class RemitDeskState(BaseModel):
    """Top-level scenario model holding the complete RemitDesk state."""
    current_time: str = Field(default="2026-03-01T08:00:00Z", description="Current simulation time (ISO-8601 timestamp).")
    id_counters: Dict[str, int] = Field(default_factory=_default_counters, description="Deterministic ID counters.")
    members: Dict[str, Member] = Field(default_factory=_default_members, description="Members keyed by member_id.")
    plans: Dict[str, Plan] = Field(default_factory=_default_plans, description="Plans keyed by plan_id.")
    providers: Dict[str, Provider] = Field(default_factory=_default_providers, description="Providers keyed by provider_id.")
    claims: Dict[str, Claim] = Field(default_factory=dict, description="Claims keyed by claim_id.")
    claim_lines: Dict[str, List[ClaimLineItem]] = Field(default_factory=dict, description="Claim line items keyed by claim_id.")
    adjudications: Dict[str, Adjudication] = Field(default_factory=dict, description="Adjudications keyed by adjudication_id.")
    remittances: Dict[str, Remittance] = Field(default_factory=dict, description="Remittances keyed by remit_id.")
    appeals: Dict[str, Appeal] = Field(default_factory=dict, description="Appeals keyed by appeal_id.")
    prior_authorizations: Dict[str, PriorAuthorization] = Field(default_factory=_default_prior_auths, description="Prior authorizations keyed by pa_id.")
    procedures: Dict[str, Procedure] = Field(default_factory=_default_procedures, description="Procedure catalog.")
    diagnoses: Dict[str, Diagnosis] = Field(default_factory=_default_diagnoses, description="ICD-10 diagnosis catalog.")
    carcs: Dict[str, CARC] = Field(default_factory=_default_carcs, description="CARC reference table.")
    rarcs: Dict[str, RARC] = Field(default_factory=_default_rarcs, description="RARC reference table.")
    ncci_bundle_pairs: List[BundlePair] = Field(default_factory=_default_bundle_pairs, description="NCCI-style bundle pairs.")
    mutually_exclusive_pairs: List[MutuallyExclusivePair] = Field(default_factory=_default_me_pairs, description="Mutually exclusive pairs.")
    medical_necessity_gates: List[MedicalNecessityGate] = Field(default_factory=_default_gates, description="Medical necessity gates.")
    valid_modifiers: List[str] = Field(default_factory=lambda: ["25", "59", "50", "80"], description="Valid CPT modifiers.")
    modifier_25_categories: List[str] = Field(default_factory=lambda: ["office_visit", "emergency", "inpatient"], description="Categories where modifier 25 is legal.")
    modifier_80_categories: List[str] = Field(default_factory=lambda: ["surgery"], description="Categories where modifier 80 is legal.")
    bilateral_capable_codes: List[str] = Field(default_factory=lambda: ["20610", "12002", "29881"], description="Codes that accept modifier 50.")
    doc_requests: Dict[str, DocRequest] = Field(default_factory=dict, description="Pending documentation requests keyed by claim_id.")
    pended_reasons: Dict[str, str] = Field(default_factory=dict, description="Pend reasons keyed by claim_id.")
    edit_logs: Dict[str, List[EditLogEntry]] = Field(default_factory=dict, description="Adjudication edit logs keyed by claim_id.")
    remitted_claim_ids: List[str] = Field(default_factory=list, description="Claims already included in a remittance.")
    payment_reversals: List[PaymentReversal] = Field(default_factory=list, description="Recorded payment reversals.")


DATABASE_SCHEMA = [
    Member, Plan, Provider, Claim, ClaimLineItem, Adjudication, Remittance, Appeal,
    PriorAuthorization, Procedure, Diagnosis, CARC, RARC, BundlePair, MutuallyExclusivePair,
    MedicalNecessityGate, Adjustment, ServiceLinePayment, ClaimPayment, LineAdjudication,
    ItemResult, TotalEntry, PaymentDetail, ProcessNote, ErrorEntry, DocRequest, EditLogEntry,
    PaymentReversal, RemitDeskState,
]


# ---------------------------------------------------------------------------
# Environment class
# ---------------------------------------------------------------------------
class RemitDesk:
    """Payer-side health claim adjudication and remittance environment."""

    def __init__(self, config: dict):
        """Initialize the environment; ALL state lives in self.config."""
        self.config = RemitDeskState(**config)

    # ---------------- helpers ----------------
    def _today(self) -> date:
        return _parse_date(self.config.current_time)

    def _today_iso(self) -> str:
        return self._today().isoformat()

    def _next_id(self, kind: str, prefix: str) -> str:
        n = self.config.id_counters.get(kind, 0) + 1
        self.config.id_counters[kind] = n
        return f"{prefix}{n}"

    def _reject(self, errors: list) -> dict:
        return {"status": "rejected", "acknowledgment": {"level": "rejected", "errors": errors}}

    def _member_eligible(self, member, plan, service_date) -> bool:
        if member is None or plan is None:
            return False
        if not member.active or not plan.active:
            return False
        return _parse_date(member.coverage_start) <= service_date <= _parse_date(member.coverage_end)

    def _age_at(self, member, service_date) -> int:
        dob = _parse_date(member.date_of_birth)
        return service_date.year - dob.year - ((service_date.month, service_date.day) < (dob.month, dob.day))

    def _modifier_legal(self, code: str, modifier: str, proc) -> bool:
        if modifier == "25":
            return proc.category in self.config.modifier_25_categories
        if modifier == "50":
            return code in self.config.bilateral_capable_codes
        if modifier == "80":
            return proc.category in self.config.modifier_80_categories
        if modifier == "59":
            return not proc.add_on
        return False

    def _has_valid_pa(self, claim, code: str) -> bool:
        if not claim.prior_auth_ref:
            return False
        pa = self.config.prior_authorizations.get(claim.prior_auth_ref)
        if pa is None:
            return False
        if pa.status != "approved":
            return False
        if pa.member_id != claim.member_id:
            return False
        dos = _parse_date(claim.service_date)
        if not (_parse_date(pa.valid_from) <= dos <= _parse_date(pa.valid_to)):
            return False
        if code not in pa.service_codes:
            return False
        return True

    def _find_duplicate(self, member_id: str, provider_id: str, service_date: date, procedure_code: str):
        for cid in sorted(self.config.claims.keys()):
            claim = self.config.claims[cid]
            if claim.status in ("rejected", "voided", "replaced"):
                continue
            if claim.member_id != member_id or claim.provider_id != provider_id:
                continue
            if _parse_date(claim.service_date) != service_date:
                continue
            lines = self.config.claim_lines.get(cid, [])
            if any(l.procedure_code == procedure_code for l in lines):
                return claim
        return None

    def _find_gate(self, proc_code: str, diagnosis_codes: list):
        for gate in self.config.medical_necessity_gates:
            if gate.procedure == proc_code and gate.trigger_diagnosis in diagnosis_codes:
                reds = [dx for dx in diagnosis_codes if dx in gate.red_flag_diagnoses]
                if not reds:
                    return gate
        return None

    def _allowed_amount(self, provider, proc, billed: float, qty: int) -> float:
        rate = provider.allowed_schedule.get(proc.code)
        if rate is not None:
            allowed = rate * qty
        elif provider.contract == "participating":
            allowed = billed
        else:
            allowed = billed * 0.7
        return round(min(allowed, billed), 2)

    def _find_prior_surgeries(self, claim, service_date):
        results = []
        for cid in sorted(self.config.claims.keys()):
            other = self.config.claims[cid]
            if cid == claim.claim_id:
                continue
            if other.member_id != claim.member_id or other.provider_id != claim.provider_id:
                continue
            if other.status in ("rejected", "voided", "replaced"):
                continue
            lines = self.config.claim_lines.get(cid, [])
            for l in lines:
                proc = self.config.procedures.get(l.procedure_code)
                if proc and proc.category == "surgery" and proc.global_period > 0:
                    if l.line_status in ("paid", "reduced"):
                        results.append((_parse_date(other.service_date), proc.global_period))
        return results

    def _prior_payment(self, claim) -> float:
        if claim is None:
            return 0.0
        if claim.last_adjudication_id:
            adj = self.config.adjudications.get(claim.last_adjudication_id)
            if adj:
                return adj.total_paid
        return 0.0

    def _claim_provider(self, claim_id: str) -> str:
        claim = self.config.claims.get(claim_id)
        return claim.provider_id if claim else ""

    def _claim_pcn(self, claim_id: str) -> str:
        claim = self.config.claims.get(claim_id)
        return claim.patient_control_number if claim else ""

    # ---------------- adjudication pipeline ----------------
    def _adjudicate(self, claim, apply_accumulators=False, appeal_reversal=False, decision_hint=None):
        member = self.config.members.get(claim.member_id)
        plan = self.config.plans.get(claim.plan_id)
        provider = self.config.providers.get(claim.provider_id)
        if member is None or plan is None or provider is None:
            raise NotFoundError("Claim references a missing member, plan, or provider.")
        lines = self.config.claim_lines.get(claim.claim_id, [])
        service_date = _parse_date(claim.service_date)
        service_end = _parse_date(claim.service_end_date)

        edit_log = []
        process_notes = []
        errors = []

        # Claim-level eligibility
        eligible = self._member_eligible(member, plan, service_date)
        edit_log.append({
            "edit_name": "member_eligibility", "line_number": None,
            "result": "pass" if eligible else "flag",
            "reason_code": None if eligible else "CO-31",
            "description": "Member active on DOS" if eligible else "Member not eligible on date of service",
        })

        # Claim-level timely filing
        days_filed = (_parse_date(claim.received_date) - service_end).days
        timely = days_filed <= plan.timely_filing_days
        edit_log.append({
            "edit_name": "timely_filing", "line_number": None,
            "result": "pass" if timely else "flag",
            "reason_code": None if timely else "CO-29",
            "description": "Filed within timely filing window" if timely
                           else f"Filed {days_filed} days after service end; window {plan.timely_filing_days} days",
        })

        codes_on_claim = [l.procedure_code for l in lines]
        me_hits = []
        for pair in self.config.mutually_exclusive_pairs:
            if pair.code_a in codes_on_claim and pair.code_b in codes_on_claim:
                me_hits.append(pair)
        bundle_hits = {}
        for pair in self.config.ncci_bundle_pairs:
            if pair.component in codes_on_claim and pair.base in codes_on_claim:
                bundle_hits[pair.component] = pair

        # Bilateral double-bill detection
        bilateral_hit_indices = set()
        by_code = {}
        for idx, l in enumerate(lines):
            by_code.setdefault(l.procedure_code, []).append(idx)
        for code in sorted(by_code.keys()):
            idxs = by_code[code]
            if len(idxs) >= 2 and "50" in lines[idxs[0]].modifiers:
                bilateral_hit_indices.update(idxs[1:])

        age = self._age_at(member, service_date)
        prior_surgeries = []
        if not appeal_reversal:
            prior_surgeries = self._find_prior_surgeries(claim, service_date)

        used_qty = {}
        line_results = []
        for idx, l in enumerate(lines):
            proc = self.config.procedures.get(l.procedure_code)
            if proc is None:
                continue
            billed = round(l.billed_amount, 2)
            unit_price = round(l.unit_price, 2)
            qty = l.quantity
            modifiers = list(l.modifiers)
            adjustments = []
            remarks = []
            adjudications = [{"category": "submitted", "amount": billed, "reason_code": None, "group_code": None}]
            denied_reasons = []

            # benefit coverage
            if proc.category not in plan.covered_categories and not appeal_reversal:
                denied_reasons.append(("CO-204", f"Service category {proc.category} not covered under benefit plan", "benefit_coverage"))

            # prior authorization
            if proc.category in plan.requires_auth_categories and not appeal_reversal:
                if not self._has_valid_pa(claim, proc.code):
                    denied_reasons.append(("CO-204", "Missing prior authorization", "prior_authorization"))
                    remarks.append("N432")

            # medical necessity gate
            if not appeal_reversal:
                gate = self._find_gate(proc.code, claim.diagnosis_codes)
                if gate:
                    denied_reasons.append((gate.reason_code, gate.description, "medical_necessity"))

            # modifier 25
            if "25" in modifiers and not appeal_reversal:
                other_lines = [o for o in lines if o.line_number != l.line_number]
                if not other_lines:
                    denied_reasons.append(("CO-4", "Modifier 25 used without a separately identifiable service", "modifier_25"))

            # modifier 59 with mutually exclusive pair
            if "59" in modifiers and not appeal_reversal:
                for pair in me_hits:
                    if l.procedure_code in (pair.code_a, pair.code_b):
                        denied_reasons.append(("OA-23", "Modifier 59 used with mutually exclusive procedure codes", "modifier_59"))
                        break

            # age/gender
            if not appeal_reversal:
                if proc.age_min is not None and age < proc.age_min:
                    denied_reasons.append(("CO-96", "Procedure code outside valid age range for member", "age_gender"))
                if proc.age_max is not None and age > proc.age_max:
                    denied_reasons.append(("CO-96", "Procedure code outside valid age range for member", "age_gender"))
                if proc.gender and member.gender != proc.gender:
                    denied_reasons.append(("CO-96", "Procedure code not valid for member gender", "age_gender"))

            # add-on without base
            if proc.add_on and not appeal_reversal:
                if proc.base_of not in codes_on_claim:
                    denied_reasons.append(("CO-96", "Add-on code billed without its required base code", "add_on_base"))

            # bundling
            if proc.code in bundle_hits and not appeal_reversal:
                denied_reasons.append(("CO-97", bundle_hits[proc.code].description, "ncci_bundle"))

            # mutually exclusive
            if not appeal_reversal:
                for pair in me_hits:
                    if l.procedure_code in (pair.code_a, pair.code_b):
                        denied_reasons.append(("OA-23", pair.description, "mutually_exclusive"))
                        break

            # bilateral double-bill
            if idx in bilateral_hit_indices and not appeal_reversal:
                denied_reasons.append(("CO-96", "Bilateral double-bill: second occurrence denied", "bilateral"))

            # global surgery period
            if not appeal_reversal and proc.category in ("office_visit", "emergency", "inpatient"):
                for surg_date, global_days in prior_surgeries:
                    delta = (service_date - surg_date).days
                    if 0 <= delta <= global_days:
                        denied_reasons.append(("CO-97", "E&M service within global surgery period", "global_surgery"))
                        break

            # MUE / frequency
            if appeal_reversal:
                payable_qty = qty
                denied_qty = 0
            else:
                used_before = used_qty.get(proc.code, 0)
                payable_qty = max(0, min(qty, proc.qty_per_dos - used_before))
                used_qty[proc.code] = used_before + payable_qty
                denied_qty = qty - payable_qty

            triggered_names = {ename for _, _, ename in denied_reasons}

            # pass entries for checks that did not trigger
            pass_checks = [
                ("benefit_coverage", f"Service category {proc.category} covered under benefit plan"),
                ("prior_authorization", "Prior authorization on file" if proc.category in plan.requires_auth_categories else "Prior authorization not required"),
                ("medical_necessity", "Medical necessity criteria satisfied"),
            ]
            if "25" in modifiers:
                pass_checks.append(("modifier_25", "Modifier 25 used with separately identifiable service"))
            if "59" in modifiers:
                pass_checks.append(("modifier_59", "Modifier 59 used appropriately"))
            pass_checks.append(("age_gender", "Age and gender match procedure requirements"))
            if proc.add_on:
                pass_checks.append(("add_on_base", "Add-on billed with required base code"))
            pass_checks.append(("ncci_bundle", "No bundling edit applies"))
            pass_checks.append(("mutually_exclusive", "No mutually exclusive edit applies"))
            if proc.code in by_code and len(by_code[proc.code]) >= 2:
                pass_checks.append(("bilateral", "No bilateral double-bill"))
            pass_checks.append(("frequency_mue", "Quantity within per-date-of-service maximum"))
            if proc.category in ("office_visit", "emergency", "inpatient"):
                pass_checks.append(("global_surgery", "No global surgery period conflict"))
            for ename, desc in pass_checks:
                if ename not in triggered_names:
                    edit_log.append({"edit_name": ename, "line_number": l.line_number, "result": "pass",
                                     "reason_code": None, "description": desc})

            # full denial?
            if denied_reasons or (payable_qty == 0 and denied_qty > 0 and not appeal_reversal):
                if denied_reasons:
                    primary = denied_reasons[0]
                    all_reasons = denied_reasons
                else:
                    primary = ("CO-96", "Quantity exceeds per-date-of-service maximum", "frequency_mue")
                    all_reasons = [primary]
                for rc, desc, ename in all_reasons:
                    edit_log.append({"edit_name": ename, "line_number": l.line_number, "result": "flag",
                                     "reason_code": rc, "description": desc})
                reason_code, desc, _ = primary
                group = reason_code.split("-")[0]
                code_num = reason_code.split("-")[1]
                adjustments.append({"group_code": group, "reason_code": code_num, "amount": billed})
                adjudications.append({"category": "denied", "amount": 0.0, "reason_code": reason_code, "group_code": group})
                line_status = "bundled" if reason_code == "CO-97" else "denied"
                process_notes.append(f"Line {l.line_number} ({proc.code}): {desc} ({reason_code}).")
                errors.append({"line_number": l.line_number, "code": reason_code})
                line_results.append({
                    "line_number": l.line_number, "procedure_code": proc.code, "modifiers": modifiers,
                    "quantity": qty, "unit_price": unit_price, "billed_amount": billed,
                    "allowed_amount": 0.0, "paid_amount": 0.0, "patient_responsibility": 0.0,
                    "line_status": line_status, "adjustments": adjustments, "remark_codes": remarks,
                    "adjudications": adjudications, "denied": True,
                    "deductible_applied": 0.0, "coins_applied": 0.0, "copay_applied": 0.0,
                })
                continue

            # payable line: MUE partial denial
            if denied_qty > 0 and not appeal_reversal:
                denied_billed = round(unit_price * denied_qty, 2)
                adjustments.append({"group_code": "CO", "reason_code": "96", "amount": denied_billed})
                adjudications.append({"category": "denied", "amount": 0.0, "reason_code": "CO-96", "group_code": "CO"})
                edit_log.append({
                    "edit_name": "frequency_mue", "line_number": l.line_number, "result": "flag",
                    "reason_code": "CO-96",
                    "description": f"Quantity exceeds per-date-of-service maximum for code {proc.code}",
                })
                process_notes.append(f"Line {l.line_number} ({proc.code}): quantity in excess of per-DOS maximum denied (CO-96).")
                errors.append({"line_number": l.line_number, "code": "CO-96"})
            billed_effective = round(billed - (unit_price * denied_qty), 2) if denied_qty > 0 else billed
            eff_qty = payable_qty if denied_qty > 0 else qty

            # pricing
            allowed = self._allowed_amount(provider, proc, billed_effective, eff_qty)
            if billed_effective > allowed + 0.0001:
                adjustments.append({"group_code": "CO", "reason_code": "45", "amount": round(billed_effective - allowed, 2)})
                edit_log.append({
                    "edit_name": "pricing", "line_number": l.line_number, "result": "flag",
                    "reason_code": "CO-45",
                    "description": "Charge exceeds fee schedule; reduced to contracted allowed amount",
                })
            else:
                edit_log.append({
                    "edit_name": "pricing", "line_number": l.line_number, "result": "pass",
                    "reason_code": None, "description": "Billed at or below allowed amount",
                })

            line_results.append({
                "line_number": l.line_number, "procedure_code": proc.code, "modifiers": modifiers,
                "quantity": qty, "unit_price": unit_price, "billed_amount": billed,
                "allowed_amount": allowed, "paid_amount": 0.0, "patient_responsibility": 0.0,
                "line_status": "pending", "adjustments": adjustments, "remark_codes": remarks,
                "adjudications": adjudications, "denied": False,
                "deductible_applied": 0.0, "coins_applied": 0.0, "copay_applied": 0.0,
            })

        # Multiple-procedure reduction (second surgery at 50% of allowed)
        surgery_lines = [r for r in line_results if not r["denied"]
                         and self.config.procedures[r["procedure_code"]].category == "surgery"]
        if len(surgery_lines) > 1:
            surgery_lines.sort(key=lambda r: r["allowed_amount"], reverse=True)
            for r in surgery_lines[1:]:
                reduction = round(r["allowed_amount"] * 0.5, 2)
                r["allowed_amount"] = round(r["allowed_amount"] - reduction, 2)
                r["adjustments"].append({"group_code": "CO", "reason_code": "59", "amount": reduction})
                r["line_status"] = "reduced"
                edit_log.append({
                    "edit_name": "multiple_procedure", "line_number": r["line_number"], "result": "flag",
                    "reason_code": "CO-59", "description": "Second surgical procedure reduced to 50% of allowed",
                })
                process_notes.append(f"Line {r['line_number']} ({r['procedure_code']}): second surgical procedure reduced to 50% of allowed (CO-59).")

        # Patient cost-share (deductible first, then coinsurance/copay, capped by OOP max)
        ded_remaining = plan.deductible_remaining
        oop_remaining = plan.oop_remaining
        total_ded_used = 0.0
        total_copay = 0.0
        total_coins = 0.0
        capped = False
        for r in line_results:
            if r["denied"] or r["allowed_amount"] <= 0:
                continue
            proc = self.config.procedures[r["procedure_code"]]
            allowed = r["allowed_amount"]
            ded = min(allowed, ded_remaining)
            remaining = round(allowed - ded, 2)
            copay = plan.copay_schedule.get(proc.category, 0.0)
            if copay and copay > 0:
                share = min(copay, remaining)
                share_kind = "copay"
            else:
                rate = plan.coinsurance_rate * (plan.network_differential if member.network == "out-of-network" else 1.0)
                share = round(remaining * rate, 2)
                share_kind = "coinsurance"
            member_line = round(ded + share, 2)
            if member_line > oop_remaining:
                member_line = round(oop_remaining, 2)
                capped = True
            ded_paid = min(ded, member_line)
            share_paid = round(member_line - ded_paid, 2)
            oop_remaining = round(oop_remaining - member_line, 2)
            ded_remaining = round(ded_remaining - ded_paid, 2)
            total_ded_used = round(total_ded_used + ded_paid, 2)
            if share_kind == "copay":
                total_copay = round(total_copay + share_paid, 2)
            else:
                total_coins = round(total_coins + share_paid, 2)
            r["deductible_applied"] = round(ded_paid, 2)
            if share_kind == "copay":
                r["copay_applied"] = round(share_paid, 2)
            else:
                r["coins_applied"] = round(share_paid, 2)
            r["patient_responsibility"] = round(member_line, 2)
            paid = round(allowed - member_line, 2)
            r["paid_amount"] = paid
            r["line_status"] = "reduced" if any(a["reason_code"] in ("45", "59", "96") for a in r["adjustments"]) else "paid"
            r["adjudications"].append({"category": "eligible", "amount": allowed, "reason_code": None, "group_code": None})
            if ded_paid > 0:
                r["adjudications"].append({"category": "deductible", "amount": round(ded_paid, 2), "reason_code": "PR-1", "group_code": "PR"})
            if share_paid > 0:
                if share_kind == "copay":
                    r["adjudications"].append({"category": "copay", "amount": round(share_paid, 2), "reason_code": "PR-3", "group_code": "PR"})
                else:
                    r["adjudications"].append({"category": "coinsurance", "amount": round(share_paid, 2), "reason_code": "PR-2", "group_code": "PR"})
            r["adjudications"].append({"category": "benefit", "amount": round(paid, 2), "reason_code": None, "group_code": None})

        if total_ded_used > 0:
            edit_log.append({"edit_name": "deductible", "line_number": None, "result": "flag",
                             "reason_code": "PR-1", "description": "Deductible applied to allowed amount"})
        if total_copay > 0:
            edit_log.append({"edit_name": "copay", "line_number": None, "result": "flag",
                             "reason_code": "PR-3", "description": "Copay applied to allowed amount"})
        if total_coins > 0:
            edit_log.append({"edit_name": "coinsurance", "line_number": None, "result": "flag",
                             "reason_code": "PR-2", "description": "Coinsurance applied to allowed amount"})
        if capped:
            edit_log.append({"edit_name": "out_of_pocket_cap", "line_number": None, "result": "flag",
                             "reason_code": "PR-2", "description": "Member liability capped at out-of-pocket maximum"})

        # COB (secondary claims)
        if claim.cob_primary_paid > 0 and not appeal_reversal:
            payable = [r for r in line_results if not r["denied"]]
            total_allowed_here = round(sum(r["allowed_amount"] for r in payable), 2)
            total_paid_here = round(sum(r["paid_amount"] for r in payable), 2)
            cap = max(0.0, round(total_allowed_here - claim.cob_primary_paid, 2))
            if total_paid_here > cap + 0.0001:
                reduction = round(total_paid_here - cap, 2)
                for r in reversed([x for x in payable if x["paid_amount"] > 0]):
                    if reduction <= 0:
                        break
                    take = min(r["paid_amount"], reduction)
                    r["paid_amount"] = round(r["paid_amount"] - take, 2)
                    r["adjustments"].append({"group_code": "CO", "reason_code": "23", "amount": round(take, 2)})
                    reduction = round(reduction - take, 2)
                edit_log.append({"edit_name": "cob", "line_number": None, "result": "flag",
                                 "reason_code": "CO-23", "description": "Impact of prior payer(s) adjudication"})
                process_notes.append("Payment reduced for impact of prior payer(s) adjudication (CO-23).")

        # Totals and determination
        total_billed = round(sum(r["billed_amount"] for r in line_results), 2)
        total_allowed = round(sum(r["allowed_amount"] for r in line_results), 2)
        total_paid = round(sum(r["paid_amount"] for r in line_results), 2)
        total_patient = round(sum(r["patient_responsibility"] for r in line_results), 2)
        total_deductible = round(sum(r["deductible_applied"] for r in line_results), 2)
        total_copay_all = round(sum(r["copay_applied"] for r in line_results), 2)
        total_coins_all = round(sum(r["coins_applied"] for r in line_results), 2)

        payable_lines = [r for r in line_results if not r["denied"]]
        denied_lines = [r for r in line_results if r["denied"]]
        if not line_results:
            claim_status = "denied"
        elif not denied_lines:
            claim_status = "paid"
        elif not payable_lines:
            claim_status = "denied"
        else:
            claim_status = "partial"

        if decision_hint == "needs_review":
            claim_status = "pended"

        outcome = "partial" if claim_status == "partial" else "complete"

        disp_parts = []
        for r in line_results:
            if r["denied"]:
                adj0 = r["adjustments"][0] if r["adjustments"] else {}
                disp_parts.append(f"Line {r['line_number']} denied ({adj0.get('group_code', '')}-{adj0.get('reason_code', '')})")
            elif r["patient_responsibility"] > 0:
                disp_parts.append(f"Line {r['line_number']} paid at allowed amount less patient responsibility")
            else:
                disp_parts.append(f"Line {r['line_number']} paid at allowed amount")
        disposition = "; ".join(disp_parts)

        if apply_accumulators and claim_status != "pended":
            plan.deductible_remaining = round(ded_remaining, 2)
            plan.oop_remaining = round(oop_remaining, 2)

        return {
            "line_results": line_results,
            "total_billed": total_billed,
            "total_allowed": total_allowed,
            "total_paid": total_paid,
            "total_patient_responsibility": total_patient,
            "totals": [
                {"category": "submitted", "amount": total_billed},
                {"category": "eligible", "amount": total_allowed},
                {"category": "deductible", "amount": total_deductible},
                {"category": "coinsurance", "amount": total_coins_all},
                {"category": "copay", "amount": total_copay_all},
                {"category": "benefit", "amount": total_paid},
            ],
            "claim_status": claim_status,
            "outcome": outcome,
            "disposition": disposition,
            "edit_log": edit_log,
            "process_notes": process_notes,
            "errors": errors,
            "deductible_used": total_deductible,
            "oop_used": total_patient,
        }

    def _finalize_adjudication(self, claim, result, payment_days=7):
        adj_id = self._next_id("adjudication", "ADJ-")
        created = self.config.current_time
        payment_date = (self._today() + timedelta(days=payment_days)).isoformat()
        payment_type = "denied" if result["claim_status"] == "denied" else result["claim_status"]
        adj = Adjudication(
            adjudication_id=adj_id,
            claim_id=claim.claim_id,
            status="active",
            outcome=result["outcome"],
            disposition=result["disposition"],
            use="claim",
            created=created,
            total_billed=result["total_billed"],
            total_allowed=result["total_allowed"],
            total_paid=result["total_paid"],
            total_patient_responsibility=result["total_patient_responsibility"],
            totals=[TotalEntry(category=t["category"], amount=t["amount"]) for t in result["totals"]],
            payment=PaymentDetail(type=payment_type, amount=result["total_paid"], date=payment_date, identifier=adj_id),
            process_notes=[ProcessNote(number=i + 1, type="display", text=note) for i, note in enumerate(result["process_notes"])],
            errors=[ErrorEntry(line_number=e["line_number"], code=e["code"]) for e in result["errors"]],
            items=[
                ItemResult(itemSequence=r["line_number"],
                           adjudication=[LineAdjudication(category=a["category"], amount=a["amount"],
                                                          reason_code=a["reason_code"], group_code=a["group_code"])
                                         for a in r["adjudications"]])
                for r in result["line_results"]
            ],
        )
        self.config.adjudications[adj_id] = adj
        claim.last_adjudication_id = adj_id
        claim.status = result["claim_status"]
        claim.updated_at = created
        if result["claim_status"] == "denied":
            claim.denial_notice_date = self._today_iso()
        # Persist line-level adjudication results back onto the line items.
        lines = self.config.claim_lines.get(claim.claim_id, [])
        for l in lines:
            r = next((x for x in result["line_results"] if x["line_number"] == l.line_number), None)
            if r is None:
                continue
            l.allowed_amount = r["allowed_amount"]
            l.paid_amount = r["paid_amount"]
            l.patient_responsibility = r["patient_responsibility"]
            l.line_status = r["line_status"]
            l.adjustments = [Adjustment(group_code=a["group_code"], reason_code=a["reason_code"], amount=a["amount"]) for a in r["adjustments"]]
            l.remark_codes = list(r["remark_codes"])
        return adj

    def _la_dict(self, la):
        d = {"category": {"coding": [{"code": la.category}]},
             "amount": {"value": round(la.amount, 2), "currency": "USD"}}
        if la.reason_code:
            d["reason"] = {"coding": [{"system": "http://x12.org/codes/claim-adjustment-reason-codes",
                                       "code": la.reason_code}]}
        return d

    def _build_claim_response(self, adj, claim, include_payment=True):
        member_id = claim.member_id
        resp = {
            "resourceType": "ClaimResponse",
            "status": adj.status,
            "type": {"coding": [{"system": "http://terminology.hl7.org/CodeSystem/claim-type", "code": claim.claim_type}]},
            "use": adj.use,
            "patient": {"reference": f"Member/{member_id}"},
            "created": adj.created,
            "insurer": {"reference": "Organization/ORG-CASCADIA"},
            "request": {"reference": f"Claim/{claim.claim_id}"},
            "outcome": adj.outcome,
            "disposition": adj.disposition,
            "item": [{"itemSequence": item.itemSequence,
                      "adjudication": [self._la_dict(la) for la in item.adjudication]}
                     for item in adj.items],
            "total": [{"category": {"coding": [{"code": t.category}]},
                       "amount": {"value": round(t.amount, 2), "currency": "USD"}}
                      for t in adj.totals],
            "processNote": [{"number": n.number, "type": n.type, "text": n.text} for n in adj.process_notes],
            "insurance": [{"sequence": 1, "focal": True,
                           "coverage": {"reference": f"Coverage/COV-{member_id.split('-')[-1]}"}}],
        }
        if include_payment:
            resp["payment"] = {
                "type": {"coding": [{"code": adj.payment.type}]},
                "amount": {"value": round(adj.payment.amount, 2), "currency": "USD"},
                "date": adj.payment.date,
            }
        return resp

    def _claim_dict(self, claim) -> dict:
        data = claim.model_dump()
        data["lines"] = [l.model_dump() for l in self.config.claim_lines.get(claim.claim_id, [])]
        return data

    def _appeal_due_date(self, appeal) -> str:
        claim = self.config.claims.get(appeal.claim_id)
        filed = _parse_date(appeal.filed_date)
        if appeal.expedited:
            return (filed + timedelta(days=3)).isoformat()
        if claim and _parse_date(claim.service_end_date) <= self._today():
            return (filed + timedelta(days=60)).isoformat()
        return (filed + timedelta(days=30)).isoformat()

    # ---------------- agent tools ----------------
    @tool
    def submit_claim(self, member_id: str, provider_id: str, plan_id: str, claim_type: str,
                     frequency_code: int, service_date: str, service_end_date: Optional[str] = None,
                     place_of_service: str = "11", diagnosis_codes: Optional[list] = None,
                     prior_auth_ref: Optional[str] = None, lines: Optional[list] = None,
                     patient_control_number: Optional[str] = None, cob_primary_paid: float = 0.0) -> dict:
        """Submit a professional claim through front-end edits.

        Args:
            member_id: Member on the claim.
            provider_id: Billing provider on the claim.
            plan_id: Plan under which the claim is submitted.
            claim_type: professional or institutional.
            frequency_code: 1 for original.
            service_date: ISO date the first service was rendered.
            service_end_date: Optional ISO end date of service.
            place_of_service: Place-of-service code.
            diagnosis_codes: ICD-10-CM diagnosis codes.
            prior_auth_ref: Optional prior authorization reference.
            lines: Service lines, each with procedure_code, modifiers, quantity, unit_price.
            patient_control_number: Provider's own claim number (CLM01).
            cob_primary_paid: Amount already paid by a primary payer.

        Returns:
            Claim with a 277CA-style acknowledgment, or a rejection acknowledgment.
        """
        if frequency_code != 1:
            raise InvalidParameterError("submit_claim accepts original claims only (frequency_code=1); use replace_claim or void_claim for corrections.")
        if claim_type not in ("professional", "institutional"):
            raise InvalidParameterError("claim_type must be professional or institutional.")
        if not lines:
            raise InvalidParameterError("Claim must include at least one service line.")
        member = self.config.members.get(member_id)
        if member is None:
            raise NotFoundError(f"Member {member_id} not found.")
        plan = self.config.plans.get(plan_id)
        if plan is None:
            raise NotFoundError(f"Plan {plan_id} not found.")
        provider = self.config.providers.get(provider_id)
        if provider is None:
            raise NotFoundError(f"Provider {provider_id} not found.")

        d_service = _parse_date(service_date)
        d_end = _parse_date(service_end_date) if service_end_date else d_service
        today = self._today()
        errors = []

        # G7 / G8
        if d_service > today:
            errors.append({"code": "CO-16", "message": "Service date cannot be in the future"})
        if d_end < d_service:
            errors.append({"code": "CO-16", "message": "Service end date before service start date"})
        # G1
        if not plan.active:
            errors.append({"code": "CO-16", "message": "Plan is inactive"})
        if not member.active:
            errors.append({"code": "CO-31", "message": "Member is inactive"})
        elif not (_parse_date(member.coverage_start) <= d_service <= _parse_date(member.coverage_end)):
            errors.append({"code": "CO-31", "message": "Member has no active coverage on the date of service"})
        # G2
        if not provider.active:
            errors.append({"code": "CO-16", "message": "Provider is inactive"})
        if not provider.npi or len(provider.npi) != 10 or not provider.npi.isdigit():
            errors.append({"code": "CO-16", "message": "Provider NPI missing or invalid"})
        if not provider.taxonomy:
            errors.append({"code": "CO-16", "message": "Provider taxonomy missing"})
        # G3 / G4
        diag_codes = diagnosis_codes or []
        if not diag_codes:
            errors.append({"code": "CO-16", "message": "Procedure requires at least one diagnosis"})
        for dx in diag_codes:
            diag = self.config.diagnoses.get(dx)
            if diag is None:
                errors.append({"code": "CO-16", "message": f"Diagnosis code {dx} not in reference data"})
            elif not (_parse_date(diag.valid_from) <= d_service <= _parse_date(diag.valid_to)):
                errors.append({"code": "CO-16", "message": f"Diagnosis code {dx} not valid for date of service"})

        parsed_lines = []
        for i, raw in enumerate(lines):
            procedure_code = str(raw.get("procedure_code", ""))
            proc = self.config.procedures.get(procedure_code)
            if proc is None:
                errors.append({"code": "CO-16", "message": f"Procedure code {procedure_code} not in reference data"})
                continue
            try:
                quantity = int(raw.get("quantity", 1))
            except (TypeError, ValueError):
                quantity = 0
            try:
                unit_price = float(raw.get("unit_price", 0.0))
            except (TypeError, ValueError):
                unit_price = -1.0
            modifiers = list(raw.get("modifiers") or [])
            if quantity < 1:
                errors.append({"code": "CO-16", "message": f"Line {i + 1} quantity must be at least 1"})
            if unit_price < 0:
                errors.append({"code": "CO-16", "message": f"Line {i + 1} unit price must be non-negative"})
            # G6
            for m in modifiers:
                if m not in self.config.valid_modifiers:
                    errors.append({"code": "CO-4", "message": f"Modifier {m} not valid"})
                elif not self._modifier_legal(procedure_code, m, proc):
                    errors.append({"code": "CO-4", "message": f"Modifier {m} not legal for procedure {procedure_code}"})
            # G5 duplicate
            if frequency_code == 1:
                dup = self._find_duplicate(member_id, provider_id, d_service, procedure_code)
                if dup is not None:
                    errors.append({"code": "CO-18", "message": "Exact duplicate claim/service"})
            parsed_lines.append({"procedure_code": procedure_code, "quantity": quantity,
                                 "unit_price": unit_price, "modifiers": modifiers})

        if errors:
            return self._reject(errors)

        claim_id = self._next_id("claim", "CLM-")
        counter = self.config.id_counters["claim"]
        pcn = patient_control_number if patient_control_number else f"PATACCT{counter}"
        total_billed = 0.0
        for pl in parsed_lines:
            total_billed = round(total_billed + pl["quantity"] * pl["unit_price"], 2)
        now = self.config.current_time
        claim = Claim(
            claim_id=claim_id, patient_control_number=pcn,
            member_id=member_id, provider_id=provider_id, plan_id=plan_id,
            claim_type=claim_type, frequency_code=frequency_code,
            received_date=self._today_iso(), service_date=service_date, service_end_date=d_end.isoformat(),
            place_of_service=place_of_service, diagnosis_codes=list(diag_codes),
            prior_auth_ref=prior_auth_ref, status="accepted", total_billed=total_billed,
            cob_primary_paid=round(cob_primary_paid, 2), created_at=now, updated_at=now,
        )
        self.config.claims[claim_id] = claim
        line_items = []
        for idx, pl in enumerate(parsed_lines, start=1):
            line_id = self._next_id("line", "LIN-")
            billed = round(pl["quantity"] * pl["unit_price"], 2)
            line_items.append(ClaimLineItem(
                line_id=line_id, claim_id=claim_id, line_number=idx,
                procedure_code=pl["procedure_code"], modifiers=list(pl["modifiers"]),
                quantity=pl["quantity"], unit_price=round(pl["unit_price"], 2), billed_amount=billed,
                allowed_amount=None, paid_amount=None, patient_responsibility=None,
                line_status="pending", adjustments=[], remark_codes=[],
            ))
        self.config.claim_lines[claim_id] = line_items
        return {
            "claim_id": claim_id,
            "patient_control_number": pcn,
            "status": "accepted",
            "received_date": self._today_iso(),
            "acknowledgment": {
                "level": "accepted",
                "claim_control_number": claim_id,
                "note": "Claim accepted; assigned control number per front-end processing (CMS Ch.24 §50.3.1).",
            },
            "lines": [
                {"line_number": li.line_number, "procedure_code": li.procedure_code,
                 "modifiers": li.modifiers, "billed_amount": li.billed_amount}
                for li in line_items
            ],
        }

    @tool
    def get_claim(self, claim_id: str) -> dict:
        """Return the Claim with its line items.

        Args:
            claim_id: Claim identifier to retrieve.

        Returns:
            Claim dictionary with lines.
        """
        claim = self.config.claims.get(claim_id)
        if claim is None:
            raise NotFoundError(f"Claim {claim_id} not found.")
        return self._claim_dict(claim)

    @tool
    def search_claims(self, status: Optional[str] = None, member_id: Optional[str] = None,
                      provider_id: Optional[str] = None, date_from: Optional[str] = None,
                      date_to: Optional[str] = None, page: int = 1, per_page: int = 20) -> dict:
        """Search claims by optional filters with pagination.

        Args:
            status: Filter by claim lifecycle status.
            member_id: Filter by member.
            provider_id: Filter by provider.
            date_from: Inclusive service-date start.
            date_to: Inclusive service-date end.
            page: Page number, starts at 1.
            per_page: Results per page.

        Returns:
            Paginated list of claim summaries.
        """
        items = []
        for cid in sorted(self.config.claims.keys()):
            claim = self.config.claims[cid]
            if status and claim.status != status:
                continue
            if member_id and claim.member_id != member_id:
                continue
            if provider_id and claim.provider_id != provider_id:
                continue
            if date_from and claim.service_date < date_from:
                continue
            if date_to and claim.service_date > date_to:
                continue
            items.append({
                "claim_id": claim.claim_id,
                "status": claim.status,
                "member_id": claim.member_id,
                "provider_id": claim.provider_id,
                "service_date": claim.service_date,
                "total_billed": claim.total_billed,
            })
        total = len(items)
        start = (page - 1) * per_page
        page_items = items[start:start + per_page]
        return {"items": page_items, "page": page, "per_page": per_page, "total": total}

    @tool
    def check_eligibility(self, member_id: str, service_date: str) -> dict:
        """Check member eligibility and accumulator balances for a date of service.

        Args:
            member_id: Member to check.
            service_date: Date of service to test eligibility against.

        Returns:
            CoverageEligibilityResponse-style dictionary.
        """
        member = self.config.members.get(member_id)
        if member is None:
            raise NotFoundError(f"Member {member_id} not found.")
        d = _parse_date(service_date)
        plan = self.config.plans.get(member.plan_id)
        eligible = member.active and plan is not None and plan.active and (
            _parse_date(member.coverage_start) <= d <= _parse_date(member.coverage_end)
        )
        if not eligible:
            return {
                "eligible": False, "member_id": member_id, "service_date": service_date,
                "plan": None, "benefit_balances": None,
                "note": "No active coverage on the date of service.",
            }
        return {
            "eligible": True, "member_id": member_id, "service_date": service_date,
            "plan": {"plan_id": plan.plan_id, "plan_name": plan.plan_name, "network": member.network},
            "benefit_balances": {"deductible_remaining": round(plan.deductible_remaining, 2),
                                 "oop_remaining": round(plan.oop_remaining, 2)},
            "note": "Eligibility verified as of date of service.",
        }

    @tool
    def run_predetermination(self, claim_id: str) -> dict:
        """Run a non-binding adjudication probe.

        Args:
            claim_id: Claim to probe.

        Returns:
            ClaimResponse-style dictionary with an edit_report; never mutates claim status or accumulators.
        """
        claim = self.config.claims.get(claim_id)
        if claim is None:
            raise NotFoundError(f"Claim {claim_id} not found.")
        result = self._adjudicate(claim, apply_accumulators=False)
        self.config.edit_logs[claim_id] = [EditLogEntry(**e) for e in result["edit_log"]]
        adj = Adjudication(
            adjudication_id=f"PRED-{claim_id}", claim_id=claim_id, status="active",
            outcome=result["outcome"], disposition=result["disposition"], use="predetermination",
            created=self.config.current_time,
            total_billed=result["total_billed"], total_allowed=result["total_allowed"],
            total_paid=result["total_paid"], total_patient_responsibility=result["total_patient_responsibility"],
            totals=[TotalEntry(category=t["category"], amount=t["amount"]) for t in result["totals"]],
            payment=PaymentDetail(type="predetermination", amount=0.0, date=None, identifier=None),
            process_notes=[ProcessNote(number=i + 1, type="display", text=note) for i, note in enumerate(result["process_notes"])],
            errors=[ErrorEntry(line_number=e["line_number"], code=e["code"]) for e in result["errors"]],
            items=[ItemResult(itemSequence=r["line_number"],
                              adjudication=[LineAdjudication(category=a["category"], amount=a["amount"],
                                                             reason_code=a["reason_code"], group_code=a["group_code"])
                                            for a in r["adjudications"]])
                   for r in result["line_results"]],
        )
        resp = self._build_claim_response(adj, claim, include_payment=False)
        resp["edit_report"] = [dict(e) for e in result["edit_log"]]
        return resp

    @tool
    def adjudicate_claim(self, claim_id: str, expedite: bool = False) -> dict:
        """Run the final adjudication pipeline on an accepted claim.

        Args:
            claim_id: Claim to adjudicate.
            expedite: If true, treated on an expedited track.

        Returns:
            ClaimResponse with payment details; updates claim status and accumulators.
        """
        claim = self.config.claims.get(claim_id)
        if claim is None:
            raise NotFoundError(f"Claim {claim_id} not found.")
        if claim.status == "held_for_documentation":
            req = self.config.doc_requests.get(claim_id)
            if req is not None and self._today_iso() > req.due_date:
                # Documentation window has lapsed: release and adjudicate without it.
                req.satisfied = True
                claim.status = "accepted"
                claim.updated_at = self.config.current_time
            else:
                raise InvalidStateError("Claim is held for documentation.")
        if claim.status != "accepted":
            raise InvalidStateError("Claim is not in accepted status or is already adjudicated.")
        result = self._adjudicate(claim, apply_accumulators=True)
        self.config.edit_logs[claim_id] = [EditLogEntry(**e) for e in result["edit_log"]]
        adj = self._finalize_adjudication(claim, result, payment_days=1 if expedite else 7)
        return self._build_claim_response(adj, claim, include_payment=True)

    @tool
    def pend_claim(self, claim_id: str, reason: Optional[str] = None) -> dict:
        """Move an adjudication-ready claim into the manual-review queue.

        Args:
            claim_id: Claim to pend.
            reason: Optional examiner note.

        Returns:
            Claim id, status, and reason.
        """
        claim = self.config.claims.get(claim_id)
        if claim is None:
            raise NotFoundError(f"Claim {claim_id} not found.")
        if claim.status not in ("accepted", "received"):
            raise InvalidStateError("Claim cannot be pended from its current state.")
        claim.status = "pended"
        claim.updated_at = self.config.current_time
        self.config.pended_reasons[claim_id] = reason or "manual_review"
        return {"claim_id": claim_id, "status": "pended", "reason": self.config.pended_reasons[claim_id]}

    @tool
    def release_claim(self, claim_id: str, decision_hint: Optional[str] = None) -> dict:
        """Release a pended claim back into adjudication.

        Args:
            claim_id: Pended claim to release.
            decision_hint: Optional examiner hint (e.g. documentation_received, needs_review).

        Returns:
            Updated claim status and resulting adjudication.
        """
        claim = self.config.claims.get(claim_id)
        if claim is None:
            raise NotFoundError(f"Claim {claim_id} not found.")
        if claim.status != "pended":
            raise InvalidStateError("Claim is not pended.")
        if decision_hint == "documentation_received" and claim_id in self.config.doc_requests:
            req = self.config.doc_requests[claim_id]
            if not req.satisfied:
                req.satisfied = True
                req.supplied = list(req.supplied) or []
        result = self._adjudicate(claim, apply_accumulators=True, decision_hint=decision_hint)
        self.config.edit_logs[claim_id] = [EditLogEntry(**e) for e in result["edit_log"]]
        if result["claim_status"] == "pended":
            claim.status = "pended"
            claim.updated_at = self.config.current_time
            return {"claim_id": claim_id, "status": "pended", "adjudication": None}
        adj = self._finalize_adjudication(claim, result)
        return {"claim_id": claim_id, "status": claim.status,
                "adjudication": {"adjudication_id": adj.adjudication_id, "outcome": adj.outcome,
                                 "total_paid": adj.total_paid}}

    @tool
    def request_additional_info(self, claim_id: str, requested_documents: Optional[list] = None,
                                due_days: int = 7) -> dict:
        """Request supporting documentation (X12 PWK workflow).

        Args:
            claim_id: Claim needing supporting documentation.
            requested_documents: Documents requested.
            due_days: 7 for fax return or 10 for mail return.

        Returns:
            Held-for-documentation status with due date and return method.
        """
        claim = self.config.claims.get(claim_id)
        if claim is None:
            raise NotFoundError(f"Claim {claim_id} not found.")
        if claim.status not in ("accepted", "received", "pended"):
            raise InvalidStateError("Claim is not in a state that can be held for documentation.")
        if due_days not in (7, 10):
            raise InvalidParameterError("due_days must be 7 (fax) or 10 (mail).")
        method = "fax" if due_days == 7 else "mail"
        due_date = (self._today() + timedelta(days=due_days)).isoformat()
        self.config.doc_requests[claim_id] = DocRequest(
            claim_id=claim_id, requested_documents=list(requested_documents or []),
            due_days=due_days, due_date=due_date, return_method=method, supplied=[], satisfied=False,
        )
        claim.status = "held_for_documentation"
        claim.updated_at = self.config.current_time
        return {"claim_id": claim_id, "status": "held_for_documentation",
                "requested_documents": list(requested_documents or []), "due_days": due_days,
                "due_date": due_date, "return_method": method}

    @tool
    def supply_additional_info(self, claim_id: str, documents: Optional[list] = None) -> dict:
        """Satisfy a pending documentation request and release the claim.

        Args:
            claim_id: Claim for which documentation is being supplied.
            documents: Documents actually supplied.

        Returns:
            Released claim status and supplied documents.
        """
        claim = self.config.claims.get(claim_id)
        if claim is None:
            raise NotFoundError(f"Claim {claim_id} not found.")
        req = self.config.doc_requests.get(claim_id)
        if req is None:
            raise InvalidStateError("No pending documentation request on claim.")
        if self._today_iso() > req.due_date:
            raise InvalidStateError("Documentation supplied after the due date is not considered.")
        req.supplied = list(documents or [])
        req.satisfied = True
        claim.status = "accepted"
        claim.updated_at = self.config.current_time
        return {"claim_id": claim_id, "status": "accepted",
                "documentation_supplied": list(documents or []), "request_satisfied": True}

    @tool
    def void_claim(self, claim_id: str, reason: Optional[str] = None) -> dict:
        """Void a claim (frequency 8), reversing any prior payment.

        Args:
            claim_id: Claim to void.
            reason: Optional reason for voiding.

        Returns:
            Voided claim with reversal detail.
        """
        claim = self.config.claims.get(claim_id)
        if claim is None:
            raise NotFoundError(f"Claim {claim_id} not found.")
        if claim.status == "voided":
            raise InvalidStateError("Claim is already voided.")
        if claim.status in ("rejected", "held_for_documentation", "replaced"):
            raise InvalidStateError("Claim cannot be voided from its current state.")
        prior_payment = self._prior_payment(claim)
        claim.frequency_code = 8
        claim.status = "voided"
        claim.updated_at = self.config.current_time
        reversal = None
        if prior_payment > 0:
            reversal = {"835_status": "22", "amount": round(prior_payment, 2)}
            self.config.payment_reversals.append(PaymentReversal(
                claim_id=claim_id, amount=round(prior_payment, 2), status_code="22",
                date=self._today_iso(), reason=reason,
            ))
        return {"claim_id": claim_id, "status": "voided", "frequency_code": 8, "reversal": reversal}

    @tool
    def replace_claim(self, original_claim_id: str, lines: Optional[list] = None) -> dict:
        """Replace a claim (frequency 7) with corrected lines and re-adjudicate.

        Args:
            original_claim_id: Original claim to replace.
            lines: Corrected service lines.

        Returns:
            Original frequency, replacement claim, and prior payment recovery.
        """
        original = self.config.claims.get(original_claim_id)
        if original is None:
            raise NotFoundError(f"Claim {original_claim_id} not found.")
        if original.status in ("rejected", "voided", "held_for_documentation", "replaced"):
            raise InvalidStateError("Original claim cannot be replaced from its current state.")
        if not lines:
            raise InvalidParameterError("Replacement claim must include at least one service line.")
        prior_payment = self._prior_payment(original)
        parsed_lines = []
        for i, raw in enumerate(lines):
            procedure_code = str(raw.get("procedure_code", ""))
            proc = self.config.procedures.get(procedure_code)
            if proc is None:
                raise InvalidParameterError(f"Procedure code {procedure_code} not in reference data.")
            try:
                quantity = int(raw.get("quantity", 1))
            except (TypeError, ValueError):
                quantity = 0
            try:
                unit_price = float(raw.get("unit_price", 0.0))
            except (TypeError, ValueError):
                unit_price = -1.0
            modifiers = list(raw.get("modifiers") or [])
            if quantity < 1 or unit_price < 0:
                raise InvalidParameterError(f"Line {i + 1} has invalid quantity or unit price.")
            for m in modifiers:
                if m not in self.config.valid_modifiers or not self._modifier_legal(procedure_code, m, proc):
                    raise InvalidParameterError(f"Modifier {m} not valid for procedure {procedure_code}.")
            parsed_lines.append({"procedure_code": procedure_code, "quantity": quantity,
                                 "unit_price": unit_price, "modifiers": modifiers})
        original.frequency_code = 7
        original.status = "replaced"
        original.updated_at = self.config.current_time
        if prior_payment > 0:
            self.config.payment_reversals.append(PaymentReversal(
                claim_id=original_claim_id, amount=round(prior_payment, 2), status_code="29",
                date=self._today_iso(), reason="claim replacement",
            ))
        claim_id = self._next_id("claim", "CLM-")
        counter = self.config.id_counters["claim"]
        pcn = f"PATACCT{counter}"
        total_billed = round(sum(pl["quantity"] * pl["unit_price"] for pl in parsed_lines), 2)
        now = self.config.current_time
        claim = Claim(
            claim_id=claim_id, patient_control_number=pcn,
            member_id=original.member_id, provider_id=original.provider_id, plan_id=original.plan_id,
            claim_type=original.claim_type, frequency_code=1,
            received_date=self._today_iso(), service_date=original.service_date,
            service_end_date=original.service_end_date, place_of_service=original.place_of_service,
            diagnosis_codes=list(original.diagnosis_codes), prior_auth_ref=original.prior_auth_ref,
            status="accepted", total_billed=total_billed, cob_primary_paid=original.cob_primary_paid,
            created_at=now, updated_at=now,
        )
        self.config.claims[claim_id] = claim
        line_items = []
        for idx, pl in enumerate(parsed_lines, start=1):
            line_id = self._next_id("line", "LIN-")
            billed = round(pl["quantity"] * pl["unit_price"], 2)
            line_items.append(ClaimLineItem(
                line_id=line_id, claim_id=claim_id, line_number=idx,
                procedure_code=pl["procedure_code"], modifiers=list(pl["modifiers"]),
                quantity=pl["quantity"], unit_price=round(pl["unit_price"], 2), billed_amount=billed,
                allowed_amount=None, paid_amount=None, patient_responsibility=None,
                line_status="pending", adjustments=[], remark_codes=[],
            ))
        self.config.claim_lines[claim_id] = line_items
        result = self._adjudicate(claim, apply_accumulators=True)
        self.config.edit_logs[claim_id] = [EditLogEntry(**e) for e in result["edit_log"]]
        self._finalize_adjudication(claim, result)
        return {
            "original_claim_id": original_claim_id,
            "original_frequency_code": 7,
            "replacement_claim_id": claim_id,
            "replacement_status": claim.status,
            "prior_payment_recovered": {"835_status": "29", "amount": round(prior_payment, 2)} if prior_payment > 0 else None,
        }

    @tool
    def generate_remittance(self, provider_id: Optional[str] = None, date: Optional[str] = None) -> dict:
        """Bundle finalized claims into an 835-style Remittance.

        Args:
            provider_id: Optional provider filter; if omitted all providers are bundled.
            date: Optional payment date; defaults to the current run date.

        Returns:
            Remittance with CLP/SVC/CAS/LQ details.
        """
        payment_date = date or self._today_iso()
        claims_to_remit = []
        for cid in sorted(self.config.claims.keys()):
            claim = self.config.claims[cid]
            if claim.status not in ("paid", "partial", "denied"):
                continue
            if cid in self.config.remitted_claim_ids:
                continue
            if provider_id and claim.provider_id != provider_id:
                continue
            claims_to_remit.append(claim)
        reversals = [r for r in self.config.payment_reversals if not r.remitted]
        if provider_id:
            reversals = [r for r in reversals if self._claim_provider(r.claim_id) == provider_id]
        remit_id = self._next_id("remittance", "RMT-")
        counter = self.config.id_counters["remittance"]
        claim_payments = []
        total_payment = 0.0
        for claim in claims_to_remit:
            lines = self.config.claim_lines.get(claim.claim_id, [])
            adj = self.config.adjudications.get(claim.last_adjudication_id) if claim.last_adjudication_id else None
            if claim.status == "denied":
                status_code = "4"
            elif claim.cob_primary_paid > 0:
                status_code = "2"
            else:
                status_code = "1"
            adjustments = []
            remark_codes = []
            seen_remarks = []
            for l in lines:
                for a in l.adjustments:
                    adjustments.append(Adjustment(group_code=a.group_code, reason_code=a.reason_code, amount=a.amount))
                for r in l.remark_codes:
                    if r not in seen_remarks:
                        seen_remarks.append(r)
                        remark_codes.append(r)
            cp = ClaimPayment(
                patient_control_number=claim.patient_control_number,
                claim_status_code=status_code,
                charge_amount=round(claim.total_billed, 2),
                payment_amount=round(adj.total_paid if adj else 0.0, 2),
                patient_responsibility=round(adj.total_patient_responsibility if adj else 0.0, 2),
                claim_pica="MC",
                claim_fica=claim.claim_id,
                service_lines=[ServiceLinePayment(line_number=l.line_number, procedure_code=l.procedure_code,
                                                  charge_amount=round(l.billed_amount, 2),
                                                  paid_amount=round(l.paid_amount or 0.0, 2))
                               for l in lines],
                adjustments=adjustments,
                remark_codes=remark_codes,
            )
            total_payment = round(total_payment + cp.payment_amount, 2)
            claim_payments.append(cp)
            self.config.remitted_claim_ids.append(claim.claim_id)
        for r in reversals:
            cp = ClaimPayment(
                patient_control_number=self._claim_pcn(r.claim_id),
                claim_status_code=r.status_code,
                charge_amount=0.0,
                payment_amount=round(-r.amount, 2),
                patient_responsibility=0.0,
                claim_pica="MC",
                claim_fica=r.claim_id,
                service_lines=[],
                adjustments=[Adjustment(group_code="CR", reason_code="1", amount=round(r.amount, 2))],
                remark_codes=[],
            )
            total_payment = round(total_payment + cp.payment_amount, 2)
            claim_payments.append(cp)
            r.remitted = True
        remit = Remittance(
            remit_id=remit_id,
            provider_id=provider_id or "ALL",
            payment_method="EFT",
            payment_amount=total_payment,
            check_or_trace_number=f"TRACE{counter}",
            payment_date=payment_date,
            claim_payments=claim_payments,
        )
        self.config.remittances[remit_id] = remit
        return remit.model_dump()

    @tool
    def get_remittance(self, remit_id: str) -> dict:
        """Return a Remittance with ExplanationOfBenefit summaries.

        Args:
            remit_id: Remittance identifier to retrieve.

        Returns:
            Remittance plus per-member EOB-style summaries.
        """
        remit = self.config.remittances.get(remit_id)
        if remit is None:
            raise NotFoundError(f"Remittance {remit_id} not found.")
        eobs = []
        for cp in remit.claim_payments:
            claim = self.config.claims.get(cp.claim_fica)
            if claim is None:
                continue
            member_id = claim.member_id
            eob = next((e for e in eobs if e["member_id"] == member_id), None)
            if eob is None:
                eob = {"member_id": member_id, "claim_id": claim.claim_id,
                       "patient_total_responsibility": 0.0, "benefit_payable": 0.0, "notes": []}
                eobs.append(eob)
            eob["patient_total_responsibility"] = round(eob["patient_total_responsibility"] + cp.patient_responsibility, 2)
            eob["benefit_payable"] = round(eob["benefit_payable"] + max(cp.payment_amount, 0.0), 2)
        return {"remittance": remit.model_dump(), "explanation_of_benefits": eobs}

    @tool
    def file_appeal(self, claim_id: str, grounds: str, justification: Optional[str] = None,
                    expedited: bool = False) -> dict:
        """File an internal appeal for a denied claim.

        Args:
            claim_id: Denied claim to appeal.
            grounds: coding_error, medical_necessity, timely_filing_proof, or benefit_coverage.
            justification: Optional human justification.
            expedited: Whether to use the 72-hour expedited track.

        Returns:
            Created Appeal with decision SLA.
        """
        claim = self.config.claims.get(claim_id)
        if claim is None:
            raise NotFoundError(f"Claim {claim_id} not found.")
        if claim.status != "denied" or not claim.denial_notice_date:
            raise InvalidStateError("Claim is not in a denial state with a denial_notice_date.")
        plan = self.config.plans.get(claim.plan_id)
        if plan is None:
            raise NotFoundError(f"Plan {claim.plan_id} not found.")
        if grounds not in ("coding_error", "medical_necessity", "timely_filing_proof", "benefit_coverage"):
            raise InvalidParameterError("Invalid appeal grounds.")
        denial_date = _parse_date(claim.denial_notice_date)
        deadline = (denial_date + timedelta(days=plan.appeal_days)).isoformat()
        filed_date = self._today_iso()
        if filed_date > deadline:
            raise AppealDeadlineExceededError(f"Appeal deadline {deadline} exceeded; appeal not created.")
        appeal_id = self._next_id("appeal", "APL-")
        appeal = Appeal(appeal_id=appeal_id, claim_id=claim_id, filed_date=filed_date,
                        appeal_deadline=deadline, type="internal", status="under_review",
                        grounds=grounds, decision_date=None, expedited=expedited)
        self.config.appeals[appeal_id] = appeal
        claim.status = "appealed"
        claim.updated_at = self.config.current_time
        service_received = _parse_date(claim.service_end_date) <= self._today()
        if expedited:
            due = (self._today() + timedelta(days=3)).isoformat()
            basis = "72 hours for expedited appeals (healthcare.gov; CMS CCIIO)"
        elif service_received:
            due = (self._today() + timedelta(days=60)).isoformat()
            basis = "60 days for services already received (healthcare.gov; CMS CCIIO)"
        else:
            due = (self._today() + timedelta(days=30)).isoformat()
            basis = "30 days for pre-service appeals (healthcare.gov; CMS CCIIO)"
        return {"appeal_id": appeal_id, "claim_id": claim_id, "filed_date": filed_date,
                "appeal_deadline": deadline, "type": "internal", "status": "under_review",
                "grounds": grounds, "decision_sla": {"due_date": due, "basis": basis}}

    @tool
    def decide_appeal(self, appeal_id: str, decision: str, rationale: Optional[str] = None) -> dict:
        """Decide an appeal under review.

        Args:
            appeal_id: Appeal to decide.
            decision: upheld, partially_reversed, or reversed.
            rationale: Optional reviewer rationale.

        Returns:
            Appeal decision; reversals re-adjudicate the claim.
        """
        appeal = self.config.appeals.get(appeal_id)
        if appeal is None:
            raise NotFoundError(f"Appeal {appeal_id} not found.")
        if appeal.status != "under_review":
            raise InvalidStateError("Appeal is not under review.")
        if decision not in ("upheld", "partially_reversed", "reversed"):
            raise InvalidParameterError("decision must be upheld, partially_reversed, or reversed.")
        claim = self.config.claims.get(appeal.claim_id)
        due = self._appeal_due_date(appeal)
        if self._today() > _parse_date(due):
            appeal.status = "deemed_exhausted"
            appeal.decision_date = self._today_iso()
            return {"appeal_id": appeal_id, "status": "deemed_exhausted",
                    "decision_date": appeal.decision_date,
                    "note": "Decision SLA missed; appeal deemed exhausted and moves to external review."}
        appeal.decision_date = self._today_iso()
        if decision == "upheld":
            appeal.status = "upheld"
            if claim is not None:
                claim.status = "denied"
                claim.updated_at = self.config.current_time
            return {"appeal_id": appeal_id, "status": "upheld", "decision_date": appeal.decision_date,
                    "rationale": rationale}
        prior_payment = self._prior_payment(claim)
        if prior_payment > 0:
            self.config.payment_reversals.append(PaymentReversal(
                claim_id=appeal.claim_id, amount=round(prior_payment, 2), status_code="29",
                date=self._today_iso(), reason="appeal reversal",
            ))
        # Ensure the re-adjudicated payment can be included in the next remittance.
        if appeal.claim_id in self.config.remitted_claim_ids:
            self.config.remitted_claim_ids.remove(appeal.claim_id)
        result = self._adjudicate(claim, apply_accumulators=True, appeal_reversal=True)
        self.config.edit_logs[appeal.claim_id] = [EditLogEntry(**e) for e in result["edit_log"]]
        adj = self._finalize_adjudication(claim, result)
        appeal.status = "partially_reversed" if decision == "partially_reversed" else "reversed"
        return {
            "appeal_id": appeal_id,
            "status": appeal.status,
            "decision_date": appeal.decision_date,
            "adjudication": {"adjudication_id": adj.adjudication_id, "outcome": adj.outcome,
                             "total_paid": adj.total_paid},
            "remittance_reversal": {"835_status": "29", "amount": round(prior_payment, 2)} if prior_payment > 0 else None,
        }

    @tool
    def escalate_external_review(self, appeal_id: str) -> dict:
        """Route an internally denied appeal to an independent review organization.

        Args:
            appeal_id: Appeal to escalate.

        Returns:
            Binding IRO decision; overturns re-adjudicate the claim.
        """
        appeal = self.config.appeals.get(appeal_id)
        if appeal is None:
            raise NotFoundError(f"Appeal {appeal_id} not found.")
        if appeal.status not in ("upheld", "deemed_exhausted"):
            raise InvalidStateError("Appeal is not eligible for external review.")
        claim = self.config.claims.get(appeal.claim_id)
        internal_decision = appeal.decision_date or self._today_iso()
        external_deadline = (_parse_date(internal_decision) + timedelta(days=60)).isoformat()
        if self._today_iso() > external_deadline:
            raise InvalidStateError("External review filing window has expired.")
        appeal.type = "external"
        decision_date = (self._today() + timedelta(days=45)).isoformat()
        overturn = appeal.grounds in ("coding_error", "timely_filing_proof")
        if overturn:
            appeal.status = "reversed"
            appeal.decision_date = decision_date
            if claim is not None:
                prior_payment = self._prior_payment(claim)
                if prior_payment > 0:
                    self.config.payment_reversals.append(PaymentReversal(
                        claim_id=appeal.claim_id, amount=round(prior_payment, 2), status_code="29",
                        date=self._today_iso(), reason="external review overturn",
                    ))
                if appeal.claim_id in self.config.remitted_claim_ids:
                    self.config.remitted_claim_ids.remove(appeal.claim_id)
                result = self._adjudicate(claim, apply_accumulators=True, appeal_reversal=True)
                self.config.edit_logs[appeal.claim_id] = [EditLogEntry(**e) for e in result["edit_log"]]
                self._finalize_adjudication(claim, result)
            return {"appeal_id": appeal_id, "type": "external", "status": "reversed",
                    "decision_date": decision_date, "decision": "binding_overturn",
                    "claim_status": claim.status if claim else "paid"}
        appeal.status = "upheld"
        appeal.decision_date = decision_date
        return {"appeal_id": appeal_id, "type": "external", "status": "upheld",
                "decision_date": decision_date, "decision": "binding_uphold",
                "claim_status": claim.status if claim else "denied"}

    @tool
    def view_member_accumulators(self, member_id: str) -> dict:
        """Return the member's current accumulator balances.

        Args:
            member_id: Member to inspect.

        Returns:
            Deductible/out-of-pocket remaining and year-to-date totals.
        """
        member = self.config.members.get(member_id)
        if member is None:
            raise NotFoundError(f"Member {member_id} not found.")
        plan = self.config.plans.get(member.plan_id)
        if plan is None:
            raise NotFoundError(f"Plan {member.plan_id} not found.")
        return {
            "member_id": member_id,
            "deductible_remaining": round(plan.deductible_remaining, 2),
            "oop_remaining": round(plan.oop_remaining, 2),
            "year_to_date": {
                "deductible_used": round(plan.deductible - plan.deductible_remaining, 2),
                "oop_used": round(plan.out_of_pocket_max - plan.oop_remaining, 2),
            },
        }

    @tool
    def view_edit_log(self, claim_id: str) -> dict:
        """Return the ordered list of edits applied during adjudication.

        Args:
            claim_id: Claim whose edit log should be shown.

        Returns:
            Ordered edit log with pass/flag results.
        """
        claim = self.config.claims.get(claim_id)
        if claim is None:
            raise NotFoundError(f"Claim {claim_id} not found.")
        edits = [e.model_dump() for e in self.config.edit_logs.get(claim_id, [])]
        return {"claim_id": claim_id, "edits": edits}


TOOL_CLASS = RemitDesk
