from __future__ import annotations
from datetime import date as _date, datetime, timedelta
from typing import Dict, List, Optional

from pydantic import BaseModel, Field

from src.utils.decorator import tool

# =============================================================================
# Reference / constants
# =============================================================================

CLAIM_TYPES = {
    "professional": "837P",
    "institutional": "837I",
    "dental": "837D",
}
PAYER_TYPES = {
    "commercial": "Commercial payer",
    "medicare": "Medicare",
    "medicaid": "Medicaid",
    "dental": "Dental benefit plan",
    "workers_comp": "Workers' compensation",
}
CARC_CODES = [
    ("CO", "16", "Claim/service lacks information", "CO"),
    ("CO", "29", "Time limit exceeded", "CO"),
    ("CO", "50", "Paid as primary", "CO"),
    ("CO", "61", "Service not covered", "CO"),
    ("CO", "109", "Coordination of benefits", "CO"),
    ("CO", "97", "Benefit not active", "CO"),
    ("CO", "96", "Non-covered charge", "CO"),
    ("PR", "204", "Not covered for this patient", "PR"),
    ("PR", "28", "Preexisting condition", "PR"),
    ("CO", "45", "Charges exceed fee schedule", "CO"),
]
RARC_CODES = [
    ("N110", "Missing/incomplete/invalid billing provider", "RARC"),
    ("N130", "Claim/service missing/incomplete procedure code", "RARC"),
    ("MA-82", "Adjustment made", "MARC"),
    ("M125", "Inquiry submitted", "MARC"),
]
GROUP_CODES = {
    "CO": "Contractual",
    "PR": "Patient responsibility",
    "OA": "Other adjustment",
    "PI": "Payor initiated",
}
STATUS_CATEGORIES = {
    "A": "Acknowledgment accepted",
    "B": "Acknowledgment rejected",
    "C": "Previously paid",
    "D": "Denied",
    "E": "Accepted for processing",
    "F": "Pending",
    "G": "Submitted but not processed",
    "H": "Hold",
    "I": "Forwarded to other payer/program",
    "M": "No information available",
    "P": "Paid",
    "R": "Resubmission accepted",
    "X": "List of requested changes",
}
EDIT_CATEGORIES = {
    "frontend": "Format/valid tests",
    "eligibility": "Coverage at DOS",
    "diagnosis": "ICD validity vs place of service",
    "coverage": "Benefit/cross-references",
    "timely_filing": "Date window",
    "benefit": "Allowable/fee schedule",
}
ERROR_CODES = {
    "PROVIDER_SUSPENDED": "Provider is suspended and cannot act.",
    "PAYER_INACTIVE": "Payer is inactive.",
    "CONTROL_NUMBER_EXHAUSTED": "ST02 out of sequence.",
    "MIN_ONE_SERVICE_LINE": "At least one service line required.",
    "CLAIM_NOT_IN_SCRUBBING": "Claim is not in scrubbing status.",
    "CLAIM_ALREADY_FORWARDED": "Claim already forwarded; cannot correct.",
    "CLAIM_ALREADY_VOIDED": "Claim is already voided.",
    "PAYER_CLAIM_ENROLLMENT_PAPER": "Payer only accepts paper claims.",
    "CLAIM_NOT_EDITED": "Claim is not in edited status.",
    "CLAIM_NOT_FORWARDED": "Claim has not been forwarded.",
    "INVALID_STATUS_CATEGORY": "Unknown status category.",
    "REMITTANCE_ALREADY_POSTED": "Remittance control number already posted.",
    "ADJUSTMENT_EXCEEDS_LINE_CHARGE": "Adjustment exceeds line charge.",
    "ADJUSTMENT_EXCEEDS_CHARGE": "Adjustment total exceeds claim charge.",
    "APPEAL_MISSED": "Appeal due date has passed.",
    "DENIAL_ALREADY_CLOSED": "Denial is already closed.",
    "REF_TABLE_NOT_FOUND": "Unknown reference table.",
    "PROVIDER_NOT_FOUND": "Provider not found.",
    "CLAIM_NOT_FOUND": "Claim not found.",
    "DENIAL_NOT_FOUND": "Denial not found.",
    "REMITTANCE_NOT_FOUND": "Remittance not found.",
    "PAYER_NOT_FOUND": "Payer not found.",
    "NPI_INVALID": "NPI must be exactly 10 digits.",
}


def _parse_date(value: str) -> _date:
    return datetime.strptime(value, "%Y-%m-%d").date()


def _today(cfg) -> str:
    return cfg.current_time[:10]


def _now_iso(cfg) -> str:
    return cfg.current_time


# =============================================================================
# Database Schema
# =============================================================================

class ClearinghouseProfile(BaseModel):
    clearinghouse_id: str = Field(default="ZZ102345678", description="X12 interchange qualified sender id")
    clearinghouse_name: str = Field(default="MediEDI Clearinghouse", description="Desk business name")
    x12_version: str = Field(default="005010", description="HIPAA version")
    acknowledgement_interval_days: int = Field(default=2, ge=0, description="277 acknowledgment turnaround")
    status_response_days: int = Field(default=5, ge=0, description="Status inquiry response window")
    policy_windows: Dict[str, int] = Field(default={
        "timely_filing_default_days": 90,
        "appeal_default_days": 180,
        "era_posting_days": 3,
    }, description="Named policy windows")


class Address(BaseModel):
    address_line: str = Field(default="", description="Street address")
    city: str = Field(default="", description="City")
    state: str = Field(default="", description="State")
    postal_code: str = Field(default="", description="Postal code")


class Provider(BaseModel):
    provider_id: str = Field(..., description="PK, PVR-<n>")
    npi: str = Field(..., description="10-digit NPI")
    tax_id: str = Field(default="", description="EIN holder id")
    legal_name: str = Field(default="", description="Legal business name")
    billing_address: Address = Field(default_factory=Address, description="Billing address")
    pay_to_identifier: str = Field(default="", description="835 payee reference")
    status: str = Field(default="active", pattern="^(active|suspended)$", description="active | suspended")
    created_at: str = Field(default="", description="ISO datetime of onboarding")


class Payer(BaseModel):
    payer_id: str = Field(..., description="PK, PYR-<n>")
    payer_name: str = Field(default="", description="Payer display name")
    entity_type_code: str = Field(default="insurance", pattern="^insurance$", description="Entity type")
    payer_control_number: str = Field(default="", description="Routed TPO id")
    claim_enrollment: str = Field(default="electronic", pattern="^(electronic|paper)$", description="electronic | paper")
    timely_filing_days: int = Field(default=90, ge=0, description="Per-payer timely filing window")
    appeal_window_days: int = Field(default=180, ge=0, description="Appeal window")
    remittance_method: str = Field(default="electronically_remit", pattern="^(electronically_remit|direct_deposit|check)$", description="Remittance method")
    status: str = Field(default="active", pattern="^(active|inactive)$", description="active | inactive")


class PayerRule(BaseModel):
    rule_id: str = Field(..., description="PK")
    payer_id: str = Field(..., description="FK to Payer")
    category: str = Field(..., pattern="^(frontend|eligibility|diagnosis|coverage|timely_filing|benefit)$", description="Edit category")
    trigger: str = Field(default="", description="Rule trigger")
    action: str = Field(..., pattern="^(reject|pend|flag)$", description="reject | pend | flag")
    window_days: Optional[int] = Field(default=None, ge=0, description="Window days for timely_filing/appeal")
    description: str = Field(default="", description="Rule description")


class ClaimLine(BaseModel):
    line_id: str = Field(..., description="PK, LN-<n>")
    claim_id: str = Field(..., description="FK to Claim")
    line_number: int = Field(..., ge=1, description="LX sequence")
    procedure_code: str = Field(default="", description="CPT/HCPCS")
    revenue_code: Optional[str] = Field(default=None, description="Institutional revenue code")
    diagnosis_code_pointer: List[int] = Field(default_factory=list, description="Diagnosis list positions")
    units: float = Field(default=1, ge=0, description="Service quantity")
    unit_charge: float = Field(default=0, ge=0, description="Charge per unit")
    line_charge: float = Field(default=0, ge=0, description="units * unit_charge")
    line_adjustment_total: float = Field(default=0, ge=0, description="Sum of CARC adjustments")
    line_status: str = Field(default="pending", pattern="^(pending|paid|denied|partial)$", description="pending | paid | denied | partial")


class Acknowledgement(BaseModel):
    category: str = Field(default="", description="277 category")
    status_code: str = Field(default="", description="277 status code")
    status_detail: str = Field(default="", description="Detail text")
    tracking_number: str = Field(default="", description="277 tracking number")


class Claim(BaseModel):
    claim_id: str = Field(..., description="PK, CLM-<n>")
    control_number: str = Field(default="", description="ST02")
    interchange_control_number: str = Field(default="", description="ISA13")
    claim_type: str = Field(default="professional", pattern="^(professional|institutional|dental)$", description="837P/837I/837D")
    provider_id: str = Field(..., description="FK to Provider")
    payer_id: str = Field(..., description="FK to Payer")
    subscriber_ref: str = Field(default="", description="NM109 subscriber id")
    patient_ref: str = Field(default="", description="Patient control number")
    date_of_service_from: str = Field(default="", description="Service start date")
    date_of_service_to: str = Field(default="", description="Service end date")
    receipt_date: str = Field(default="", description="Intake date")
    diagnoses: List[str] = Field(default_factory=list, description="ICD-10 codes")
    total_charge_amount: float = Field(default=0, ge=0, description="Sum of line charges")
    total_paid_amount: Optional[float] = Field(default=None, ge=0, description="Set on adjudication")
    status: str = Field(default="intake", pattern="^(intake|scrubbing|edited|forwarded|acknowledged|pending|adjudicated|remitted|denied|reversed)$", description="Claim state machine")
    edit_flag: Optional[str] = Field(default=None, pattern="^(clean|flagged)$", description="clean | flagged")
    forwarded_at: Optional[str] = Field(default=None, description="ISO datetime of forward")
    acknowledgment: Optional[Acknowledgement] = Field(default=None, description="277 acknowledgment")
    timely_filing_due_date: str = Field(default="", description="Derived timely filing deadline")
    resubmission_of_claim_id: Optional[str] = Field(default=None, description="Parent claim id")
    created_at: str = Field(default="", description="ISO datetime")
    updated_at: str = Field(default="", description="ISO datetime")


class ClaimStatusInquiry(BaseModel):
    inquiry_id: str = Field(..., description="PK, INQ-<n>")
    claim_id: str = Field(..., description="FK to Claim")
    submitted_at: str = Field(default="", description="ISO datetime of 276 submission")
    response: Optional[Acknowledgement] = Field(default=None, description="277 response")


class RemittanceAdvice(BaseModel):
    remittance_id: str = Field(..., description="PK, ERA-<n>")
    control_number: str = Field(default="", description="X12 835 control number")
    payer_id: str = Field(..., description="FK to Payer")
    provider_id: str = Field(..., description="FK to Provider")
    claim_id: str = Field(..., description="FK to Claim")
    payer_claim_control_number: str = Field(default="", description="Payer claim reference")
    total_claim_charge: float = Field(default=0, ge=0, description="Claim charge")
    total_payer_payment: float = Field(default=0, ge=0, description="Net paid amount")
    claim_status: str = Field(default="paid", pattern="^(paid|denied|partial|processed_as_primary|reversed)$", description="ERA status")
    refund_indicator: bool = Field(default=False, description="True when reversal ERA")
    payment_method: str = Field(default="electronic", pattern="^(electronic|check)$", description="electronic | check")
    paid_at: str = Field(default="", description="Payer payment date")
    posted_at: str = Field(default="", description="ISO datetime of posting")


class RemittanceAdjustment(BaseModel):
    adjustment_id: str = Field(..., description="PK, ADJ-<n>")
    remittance_id: str = Field(..., description="FK to RemittanceAdvice")
    claim_line_id: Optional[str] = Field(default=None, description="Line-level; null for claim-level")
    group_code: str = Field(..., pattern="^(CO|PR|OA|PI)$", description="CARC group")
    reason_code: str = Field(default="", description="CARC code")
    adjustment_amount: float = Field(default=0, ge=0, description="Dollar amount")
    remark_codes: List[str] = Field(default_factory=list, description="RARC/MARC remark list")
    quantity: Optional[float] = Field(default=None, ge=0, description="Service quantity")


class Denial(BaseModel):
    denial_id: str = Field(..., description="PK, DEN-<n>")
    claim_id: str = Field(..., description="FK to Claim")
    line_ids: List[str] = Field(default_factory=list, description="Denied line ids")
    primary_reason: str = Field(default="", description="Group+code e.g. CO-16")
    remarks: str = Field(default="", description="Free-text notes")
    status: str = Field(default="open", pattern="^(open|appealed|resubmitted|closed)$", description="Denial state")
    appeal_due_date: str = Field(default="", description="Derived appeal deadline")
    appeal_filed_at: Optional[str] = Field(default=None, description="ISO datetime when appealed")
    resolution: Optional[str] = Field(default=None, pattern="^(overturned|upheld|corrected_and_paid|withdrawn)$", description="Closure resolution")


class DeskEvent(BaseModel):
    event_id: str = Field(..., description="PK")
    claim_id: str = Field(default="", description="FK to Claim")
    type: str = Field(default="", description="Event type")
    created_at: str = Field(default="", description="ISO datetime")
    payload_ref: str = Field(default="", description="Reference to related record")


class ReportFinding(BaseModel):
    rule_id: str = Field(default="", description="Rule id")
    category: str = Field(default="", description="Edit category")
    trigger: str = Field(default="", description="Rule trigger")
    action: str = Field(default="", description="reject | pend | flag")
    line_id: Optional[str] = Field(default=None, description="Line if line-level")
    message: str = Field(default="", description="Finding message")


class ComplianceCheck(BaseModel):
    check: str = Field(..., description="Check name")
    status: str = Field(..., pattern="^(pass|fail)$", description="pass | fail")
    detail: str = Field(default="", description="Detail")


class DeadlineRow(BaseModel):
    deadline_id: str = Field(..., description="Computed identifier")
    category: str = Field(..., pattern="^(acknowledgment|status_response|timely_filing|appeal|era_posting)$", description="Deadline category")
    subject_type: str = Field(..., description="claim | denial | remittance | inquiry")
    subject_id: str = Field(..., description="Subject id")
    obligation: str = Field(..., description="Obligation name")
    basis_at: str = Field(..., description="Clock start date")
    due_at: str = Field(..., description="Due date")
    hours_remaining: int = Field(..., description="Hours until due")
    status: str = Field(..., pattern="^(met|due|at_risk|missed)$", description="Deadline status")
    consequence: str = Field(default="", description="Consequence of missing")
    statutory_basis: str = Field(default="", description="Standard reference")


class MainModel(BaseModel):
    current_time: str = Field(default="2025-11-12T08:00:00Z", description="Current time ISO-8601 (the only clock)")
    profile: ClearinghouseProfile = Field(default_factory=ClearinghouseProfile, description="Desk identity and clock config")
    providers: Dict[str, Provider] = Field(default={}, description="Providers by id")
    payers: Dict[str, Payer] = Field(default={}, description="Payers by id")
    payer_rules: Dict[str, PayerRule] = Field(default={}, description="Payer rules by id")
    claims: Dict[str, Claim] = Field(default={}, description="Claims by id")
    inquiries: Dict[str, ClaimStatusInquiry] = Field(default={}, description="Status inquiries by id")
    remittances: Dict[str, RemittanceAdvice] = Field(default={}, description="Remittances by id")
    adjustments: Dict[str, RemittanceAdjustment] = Field(default={}, description="Adjustments by id")
    denials: Dict[str, Denial] = Field(default={}, description="Denials by id")
    events: List[DeskEvent] = Field(default_factory=list, description="Append-only audit ledger")
    lines: Dict[str, ClaimLine] = Field(default={}, description="Claim service lines by id")
    seq: Dict[str, int] = Field(default={}, description="ID sequence counters (internal)")

    model_config = {"extra": "allow"}


DATABASE_SCHEMA = [
    ClearinghouseProfile, Address, Provider, Payer, PayerRule, ClaimLine,
    Acknowledgement, Claim, ClaimStatusInquiry, RemittanceAdvice,
    RemittanceAdjustment, Denial, DeskEvent, ReportFinding, ComplianceCheck,
    DeadlineRow, MainModel,
]

AUTHORING_POLICY = {
    "seed": [
        "/payers", "/payer_rules", "/providers", "/claims", "/inquiries",
        "/remittances", "/adjustments", "/denials", "/events",
    ],
    "advance": ["/current_time"],
    "protected": [
        "/claims/*/claim_id", "/claims/*/control_number", "/claims/*/interchange_control_number",
        "/providers/*/provider_id", "/payers/*/payer_id", "/payer_rules/*/rule_id",
        "/denials/*/denial_id", "/remittances/*/remittance_id", "/inquiries/*/inquiry_id",
    ],
    "collections": {
        "/providers": {"key": "provider_id"},
        "/payers": {"key": "payer_id"},
        "/payer_rules": {"key": "rule_id"},
        "/claims": {"key": "claim_id"},
        "/inquiries": {"key": "inquiry_id"},
        "/remittances": {"key": "remittance_id"},
        "/adjustments": {"key": "adjustment_id"},
        "/denials": {"key": "denial_id"},
    },
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Domain invariants for authoring. No inputs mutated."""
    if mode == "seed":
        return
    bc = before.get("claims", {})
    ac = after.get("claims", {})
    for cid, cand in ac.items():
        old = bc.get(cid)
        if old is None:
            continue
        for f in ("claim_id", "control_number", "interchange_control_number", "provider_id", "payer_id"):
            if old.get(f) != cand.get(f):
                raise ValueError(f"Protected field {f} of claim {cid} changed from {old.get(f)} to {cand.get(f)}")
    br = before.get("remittances", {})
    ar = after.get("remittances", {})
    for rid, ra in ar.items():
        if rid in br:
            continue
        cn = ra.get("control_number")
        cid = ra.get("claim_id")
        for other in ar.values():
            if other.get("remittance_id") == rid:
                continue
            if other.get("control_number") == cn and other.get("claim_id") == cid:
                raise ValueError(f"Duplicate control number {cn} for claim {cid}")


# =============================================================================
# Environment class
# =============================================================================

class MedicalClaimClearinghouse:
    def __init__(self, config: dict):
        self.config = MainModel(**config)
        self._seed_reference()

    # ---- helpers ---------------------------------------------------------

    def _seed_reference(self):
        if not self.config.payers:
            self.config.payers = {
                "PYR-1": Payer(payer_id="PYR-1", payer_name="Aetna Commercial", claim_enrollment="electronic",
                               payer_control_number="TPO-1", timely_filing_days=90, appeal_window_days=180, remittance_method="electronically_remit"),
                "PYR-2": Payer(payer_id="PYR-2", payer_name="Medicare Part B", claim_enrollment="electronic",
                               payer_control_number="TPO-2", timely_filing_days=180, appeal_window_days=180, remittance_method="direct_deposit"),
                "PYR-3": Payer(payer_id="PYR-3", payer_name="Blue Cross Blue Shield IL", claim_enrollment="electronic",
                               payer_control_number="TPO-3", timely_filing_days=90, appeal_window_days=180, remittance_method="electronically_remit"),
                "PYR-4": Payer(payer_id="PYR-4", payer_name="State Medicaid", claim_enrollment="paper",
                               payer_control_number="TPO-4", timely_filing_days=120, appeal_window_days=60, remittance_method="check"),
            }
        if not self.config.payer_rules:
            self.config.payer_rules = {
                "RULE-1": PayerRule(rule_id="RULE-1", payer_id="PYR-3", category="diagnosis",
                                    trigger="diagnosis_invalid_for_place_of_service", action="reject",
                                    description="Diagnosis invalid for this place of service."),
                "RULE-2": PayerRule(rule_id="RULE-2", payer_id="PYR-3", category="timely_filing",
                                    trigger="service_outside_timely_filing_window", action="reject", window_days=90,
                                    description="Service date exceeds timely filing window."),
                "RULE-3": PayerRule(rule_id="RULE-3", payer_id="PYR-3", category="frontend",
                                    trigger="missing_procedure_code", action="pend",
                                    description="Procedure code missing on a service line."),
                "RULE-4": PayerRule(rule_id="RULE-4", payer_id="PYR-1", category="coverage",
                                    trigger="benefit_not_active", action="flag",
                                    description="Benefit not active at DOS."),
                "RULE-5": PayerRule(rule_id="RULE-5", payer_id="PYR-4", category="frontend",
                                    trigger="paper_requires_original_signature", action="reject",
                                    description="Paper payer requires original signature."),
            }
        if not self.config.providers:
            self.config.providers = {
                "PVR-1": Provider(provider_id="PVR-1", npi="1234567890", tax_id="12-3456789",
                                  legal_name="Northside Medical Group",
                                  billing_address=Address(address_line="100 Main St", city="Springfield", state="IL", postal_code="62701"),
                                  pay_to_identifier="PAYTO-1"),
                "PVR-2": Provider(provider_id="PVR-2", npi="2345678901", tax_id="98-7654321",
                                  legal_name="Sunrise Family Practice",
                                  billing_address=Address(address_line="200 Oak Ave", city="Chicago", state="IL", postal_code="60601"),
                                  pay_to_identifier="PAYTO-2"),
            }

    def _seq(self, key):
        nxt = self.config.seq.get(key, 0) + 1
        self.config.seq[key] = nxt
        return nxt

    def _next_provider_id(self):
        return f"PVR-{self._seq('provider')}"

    def _next_claim_id(self):
        return f"CLM-{self._seq('claim')}"

    def _next_line_id(self):
        return f"LN-{self._seq('line')}"

    def _next_inquiry_id(self):
        return f"INQ-{self._seq('inquiry')}"

    def _next_remittance_id(self):
        return f"ERA-{self._seq('remittance')}"

    def _next_adjustment_id(self):
        return f"ADJ-{self._seq('adjustment')}"

    def _next_denial_id(self):
        return f"DEN-{self._seq('denial')}"

    def _next_event_id(self):
        return f"EVT-{self._seq('event')}"

    def _next_control_number(self):
        existing = set(c.control_number for c in self.config.claims.values())
        n = 1
        while f"{n:04d}" in existing:
            n += 1
        if n > 9999:
            raise ValueError("CONTROL_NUMBER_EXHAUSTED")
        return f"{n:04d}"

    def _next_interchange(self, control: str):
        return f"13{control}"

    def _log_event(self, claim_id, etype, payload_ref=""):
        self.config.events.append(DeskEvent(
            event_id=self._next_event_id(), claim_id=claim_id, type=etype,
            created_at=_now_iso(self.config), payload_ref=payload_ref))

    def _add_days(self, date_str, days):
        return (datetime.strptime(date_str, "%Y-%m-%d").date() + timedelta(days=days)).isoformat()

    def _add_days_date(self, date_str, days):
        return _parse_date(date_str) + timedelta(days=days)

    def _deadline_status(self, due_str, today_str):
        due = datetime.strptime(due_str, "%Y-%m-%d").date()
        today = datetime.strptime(today_str, "%Y-%m-%d").date()
        diff = (due - today).days
        if diff < 0:
            return "missed"
        return "due"

    def _hours_remaining(self, due_str, today_str):
        due = datetime.strptime(due_str, "%Y-%m-%d").date()
        today = datetime.strptime(today_str, "%Y-%m-%d").date()
        return max((due - today).days * 24, 0)

    def _add_inquiry_response(self, inquiry, category, status_code, status_detail, tracking_number):
        inquiry.response = Acknowledgement(
            category=category, status_code=status_code,
            status_detail=status_detail, tracking_number=tracking_number,
        )
        inquiry.response.__dict__["responded_at"] = _now_iso(self.config)

    def _derive_deadlines(self, claim_id=None, category=None, subject_id=None):
        today = _today(self.config)
        rows = []
        claims = [self.config.claims[c] for c in self.config.claims] if claim_id is None else [self.config.claims.get(claim_id)]

        for claim in claims:
            if claim is None:
                continue
            if claim.forwarded_at:
                fwd_date = claim.forwarded_at[:10]
                due = self._add_days(fwd_date, self.config.profile.acknowledgement_interval_days)
                ostatus = "met" if claim.acknowledgment else self._deadline_status(due, today)
                if (category is None or category == "acknowledgment") and (subject_id is None or subject_id == claim.claim_id):
                    rows.append(DeadlineRow(
                        deadline_id=f"DL-ACK-{claim.claim_id}", category="acknowledgment",
                        subject_type="claim", subject_id=claim.claim_id,
                        obligation="acknowledgment_due", basis_at=fwd_date, due_at=due,
                        hours_remaining=self._hours_remaining(due, today), status=ostatus,
                        consequence="Claim may be pended by payer.", statutory_basis="005010X212"))
            if claim.timely_filing_due_date:
                due = claim.timely_filing_due_date
                if (category is None or category == "timely_filing") and (subject_id is None or subject_id == claim.claim_id):
                    met = claim.forwarded_at is not None
                    rows.append(DeadlineRow(
                        deadline_id=f"DL-TF-{claim.claim_id}", category="timely_filing",
                        subject_type="claim", subject_id=claim.claim_id,
                        obligation="timely_filing", basis_at=claim.date_of_service_to, due_at=due,
                        hours_remaining=self._hours_remaining(due, today),
                        status="met" if met else self._deadline_status(due, today),
                        consequence="Claim rejected with CARC CO-29.", statutory_basis="005010X221"))
            for rem in self.config.remittances.values():
                if rem.claim_id == claim.claim_id and rem.claim_status != "reversed":
                    if category is None or category == "era_posting":
                        due = self._add_days(rem.paid_at, self.config.profile.policy_windows.get("era_posting_days", 3))
                        rows.append(DeadlineRow(
                            deadline_id=f"DL-ERA-{rem.remittance_id}", category="era_posting",
                            subject_type="remittance", subject_id=rem.remittance_id,
                            obligation="era_posting", basis_at=rem.paid_at, due_at=due,
                            hours_remaining=self._hours_remaining(due, today),
                            status=self._deadline_status(due, today),
                            consequence="ERA posting delay.", statutory_basis="005010X221A1"))
            for den in self.config.denials.values():
                if den.claim_id == claim.claim_id:
                    if category is None or category == "appeal":
                        base = den.appeal_due_date
                        rows.append(DeadlineRow(
                            deadline_id=f"DL-APL-{den.denial_id}", category="appeal",
                            subject_type="denial", subject_id=den.denial_id,
                            obligation="appeal_filing", basis_at=today, due_at=den.appeal_due_date,
                            hours_remaining=self._hours_remaining(den.appeal_due_date, today),
                            status="met" if den.status == "closed" else self._deadline_status(den.appeal_due_date, today),
                            consequence="CARC appeal forfeited.", statutory_basis="005010X221"))

        for inq in self.config.inquiries.values():
            if (category is None or category == "status_response") and (subject_id is None or subject_id == inq.inquiry_id):
                due = self._add_days(inq.submitted_at[:10], self.config.profile.status_response_days)
                met = inq.response is not None
                rows.append(DeadlineRow(
                    deadline_id=f"DL-SR-{inq.inquiry_id}", category="status_response",
                    subject_type="inquiry", subject_id=inq.inquiry_id,
                    obligation="status_response_due", basis_at=inq.submitted_at[:10], due_at=due,
                    hours_remaining=self._hours_remaining(due, today),
                    status="met" if met else self._deadline_status(due, today),
                    consequence="Claim status unknown.", statutory_basis="005010X212"))
        return rows

    # ---- Profile / reference tools ----------------------------------------

    @tool
    def get_clearinghouse_profile(self) -> dict:
        """Identify the desk and the clock; precondition for every dated derivation.

        Returns:
            The ClearinghouseProfile with today computed from the environment clock.
        """
        p = self.config.profile
        return {
            "clearinghouse_id": p.clearinghouse_id,
            "clearinghouse_name": p.clearinghouse_name,
            "x12_version": p.x12_version,
            "acknowledgement_interval_days": p.acknowledgement_interval_days,
            "status_response_days": p.status_response_days,
            "policy_windows": dict(p.policy_windows),
            "today": _today(self.config),
        }

    @tool
    def get_reference_data(self, table: str, filter: Optional[str] = None) -> dict:
        """Discover closed vocabularies for authoring valid create/update calls.

        Args:
            table: Reference table name; one of claim_types, payer_types, car_codes,
                rarc_codes, group_codes, status_categories, edit_categories, error_codes.
            filter: Optional substring filter on code or description.

        Returns:
            Reference rows and total_results, or an error naming the valid tables.
        """
        if table == "claim_types":
            data = [{"code": k, "description": v} for k, v in CLAIM_TYPES.items()]
        elif table == "payer_types":
            data = [{"code": k, "description": v} for k, v in PAYER_TYPES.items()]
        elif table == "car_codes":
            data = [{"code": f"{g}-{c}", "description": d, "group": g} for g, c, d, _ in CARC_CODES]
        elif table == "rarc_codes":
            data = [{"code": c, "description": d, "group": g} for c, d, g in RARC_CODES]
        elif table == "group_codes":
            data = [{"code": k, "description": v, "group": k} for k, v in GROUP_CODES.items()]
        elif table == "status_categories":
            data = [{"code": k, "description": v} for k, v in STATUS_CATEGORIES.items()]
        elif table == "edit_categories":
            data = [{"code": k, "description": v} for k, v in EDIT_CATEGORIES.items()]
        elif table == "error_codes":
            data = [{"code": k, "description": v} for k, v in ERROR_CODES.items()]
        else:
            # The valid table names are the only machine-readable vocabulary for this
            # tool, so the refusal must enumerate them for the caller.
            valid_tables = (
                "claim_types, payer_types, car_codes, rarc_codes, group_codes, "
                "status_categories, edit_categories, error_codes"
            )
            return {"error": {"code": "REF_TABLE_NOT_FOUND", "severity": "reject",
                              "message": f"Unknown reference table: {table}. Valid tables: {valid_tables}."}}
        if filter:
            fl = filter.lower()
            data = [d for d in data if fl in d["code"].lower() or fl in d["description"].lower()]
        return {"rows": data, "total_results": len(data)}

    # ---- Provider tools ---------------------------------------------------

    @tool
    def create_provider(self, npi: str, tax_id: str, legal_name: str, billing_address: dict, pay_to_identifier: str) -> dict:
        """Onboard a Provider so it can submit claims.

        Args:
            npi: 10-digit NPI.
            tax_id: EIN holder id.
            legal_name: Legal business name.
            billing_address: address_line/city/state/postal_code dict.
            pay_to_identifier: 835 payee reference.

        Returns:
            The created provider.
        """
        if not npi or not npi.isdigit() or len(npi) != 10:
            return {"error": {"code": "NPI_INVALID", "severity": "reject", "message": "NPI must be exactly 10 digits."}}
        # Advance the provider sequence past all existing ids so we never collide.
        taken = set()
        for pid in self.config.providers:
            try:
                n = int(pid.split("-")[1])
            except (IndexError, ValueError):
                continue
            taken.add(n)
        next_n = 1
        while next_n in taken:
            next_n += 1
        pid = f"PVR-{next_n}"
        # Keep the internal sequence pointer ahead of the minted id.
        self.config.seq["provider"] = max(self.config.seq.get("provider", 0), next_n)
        addr = Address(**{k: v for k, v in billing_address.items()})
        prov = Provider(provider_id=pid, npi=npi, tax_id=tax_id, legal_name=legal_name,
                        billing_address=addr, pay_to_identifier=pay_to_identifier,
                        created_at=_now_iso(self.config))
        self.config.providers[pid] = prov
        self._log_event("", "provider_created", pid)
        return prov.model_dump()

    @tool
    def get_provider(self, provider_id: str) -> dict:
        """Read a Provider by id.

        Args:
            provider_id: Provider PK.

        Returns:
            The provider record.
        """
        prov = self.config.providers.get(provider_id)
        if not prov:
            return {"error": {"code": "PROVIDER_NOT_FOUND", "severity": "reject", "message": f"No provider {provider_id}."}}
        return prov.model_dump()

    @tool
    def list_providers(self, npi: Optional[str] = None, status: Optional[str] = None, limit: int = 20) -> dict:
        """Discover Provider ids.

        Args:
            npi: Filter by NPI.
            status: Filter by active | suspended.
            limit: Page size.

        Returns:
            Paged provider list.
        """
        items = []
        for pid in sorted(self.config.providers.keys()):
            p = self.config.providers[pid]
            if npi and npi != p.npi:
                continue
            if status and status != p.status:
                continue
            items.append({"provider_id": p.provider_id, "npi": p.npi, "legal_name": p.legal_name, "status": p.status})
        items = items[:limit]
        return {"items": items, "next_page_token": None, "total_results": len(items)}

    # ---- Payer tools ------------------------------------------------------

    @tool
    def get_payer(self, payer_id: str) -> dict:
        """Read a Payer and its derived windows.

        Args:
            payer_id: Payer PK.

        Returns:
            The payer record plus derived windows.
        """
        p = self.config.payers.get(payer_id)
        if not p:
            return {"error": {"code": "PAYER_NOT_FOUND", "severity": "reject", "message": f"No payer {payer_id}."}}
        out = p.model_dump()
        out["derived"] = {
            "timely_filing_due_from_dos": p.timely_filing_days,
            "appeal_due_from_denial": p.appeal_window_days,
        }
        return out

    @tool
    def list_payers(self, payer_name: Optional[str] = None, claim_enrollment: Optional[str] = None, limit: int = 20) -> dict:
        """Discover Payer ids.

        Args:
            payer_name: Substring filter on name.
            claim_enrollment: electronic | paper.
            limit: Page size.

        Returns:
            Paged payer list.
        """
        items = []
        for pid in sorted(self.config.payers.keys()):
            p = self.config.payers[pid]
            if payer_name and payer_name.lower() not in p.payer_name.lower():
                continue
            if claim_enrollment and claim_enrollment != p.claim_enrollment:
                continue
            items.append({"payer_id": p.payer_id, "payer_name": p.payer_name,
                          "claim_enrollment": p.claim_enrollment, "timely_filing_days": p.timely_filing_days,
                          "status": p.status})
        items = items[:limit]
        return {"items": items, "next_page_token": None, "total_results": len(items)}

    # ---- Payer rule tools -------------------------------------------------

    @tool
    def list_payer_rules(self, payer_id: Optional[str] = None, category: Optional[str] = None, action: Optional[str] = None) -> dict:
        """Discover payer edit rules.

        Args:
            payer_id: Filter by payer.
            category: Filter by edit category.
            action: Filter by reject | pend | flag.

        Returns:
            Paged rule list.
        """
        items = []
        for rid in sorted(self.config.payer_rules.keys()):
            r = self.config.payer_rules[rid]
            if payer_id and r.payer_id != payer_id:
                continue
            if category and r.category != category:
                continue
            if action and r.action != action:
                continue
            items.append(r.model_dump())
        return {"items": items[:50], "total_results": len(items)}

    @tool
    def get_payer_rule(self, rule_id: str) -> dict:
        """Read a single PayerRule.

        Args:
            rule_id: Rule PK.

        Returns:
            The rule.
        """
        r = self.config.payer_rules.get(rule_id)
        if not r:
            return {"error": {"code": "REF_TABLE_NOT_FOUND", "severity": "reject", "message": f"Unknown rule {rule_id}."}}
        return r.model_dump()

    # ---- Claim intake -----------------------------------------------------

    @tool
    def intake_claim(self, provider_id: str, payer_id: str, claim_type: str, subscriber_ref: str,
                     patient_ref: str, date_of_service_from: str, date_of_service_to: str,
                     diagnoses: list, service_lines: list, receipt_date: str) -> dict:
        """Accept a provider 837 and create the Claim in intake status, minting control numbers.

        Args:
            provider_id: Provider PK.
            payer_id: Payer PK.
            claim_type: professional | institutional | dental.
            subscriber_ref: Subscriber id.
            patient_ref: Patient control number.
            date_of_service_from: Service start YYYY-MM-DD.
            date_of_service_to: Service end YYYY-MM-DD.
            diagnoses: ICD-10 codes.
            service_lines: Array of {procedure_code, revenue_code?, diagnosis_code_pointer, units, unit_charge}.
            receipt_date: Intake date YYYY-MM-DD.

        Returns:
            The created Claim with lines.
        """
        prov = self.config.providers.get(provider_id)
        if not prov:
            return {"error": {"code": "PROVIDER_NOT_FOUND", "severity": "reject", "message": f"No provider {provider_id}."}}
        if prov.status == "suspended":
            return {"error": {"code": "PROVIDER_SUSPENDED", "severity": "reject",
                              "message": f"Provider {provider_id} is suspended and cannot submit claims.",
                              "segment_ref": "ISA*ZZ*ZZ102345678", "control_number": None}}
        payer = self.config.payers.get(payer_id)
        if not payer:
            return {"error": {"code": "PAYER_NOT_FOUND", "severity": "reject", "message": f"No payer {payer_id}."}}
        if payer.status == "inactive":
            return {"error": {"code": "PAYER_INACTIVE", "severity": "reject", "message": f"Payer {payer_id} is inactive."}}
        if claim_type not in CLAIM_TYPES:
            return {"error": {"code": "INVALID_STATUS_CATEGORY", "severity": "reject", "message": f"Unknown claim type {claim_type}."}}
        if not service_lines:
            return {"error": {"code": "MIN_ONE_SERVICE_LINE", "severity": "reject", "message": "At least one service line is required."}}

        if not isinstance(service_lines, list) or not all(isinstance(sl, dict) for sl in service_lines):
            return {"error": {"code": "MIN_ONE_SERVICE_LINE", "severity": "reject", "message": "service_lines must be a list of objects."}}
        for d in (date_of_service_from, date_of_service_to, receipt_date):
            try:
                _parse_date(d)
            except (ValueError, TypeError):
                return {"error": {"code": "INVALID_STATUS_CATEGORY", "severity": "reject", "message": f"Invalid date {d}."}}
        # G6: enforce timely filing against the intake/receipt clock.
        payr = self.config.payers.get(payer_id)
        pdays = payr.timely_filing_days if payr else 90
        for r in self.config.payer_rules.values():
            if r.payer_id == payer_id and r.category == "timely_filing" and r.window_days is not None:
                pdays = r.window_days
                break
        window_end = self._add_days_date(date_of_service_to, pdays)
        try:
            rcpt = _parse_date(receipt_date)
        except (ValueError, TypeError):
            return {"error": {"code": "INVALID_STATUS_CATEGORY", "severity": "reject", "message": f"Invalid receipt date {receipt_date}."}}
        if rcpt > window_end:
            return {"error": {"code": "CLAIM_NOT_EDITED", "severity": "reject", "message": "Timely filing window has passed at intake."}}

        lines = []
        total = 0.0
        for i, sl in enumerate(service_lines, start=1):
            procedure = sl.get("procedure_code", "")
            revenue = sl.get("revenue_code")
            ptr = sl.get("diagnosis_code_pointer", [])
            units = float(sl.get("units", 1))
            uc = float(sl.get("unit_charge", 0))
            lc = round(units * uc, 2)
            total += lc
            lines.append(ClaimLine(line_id=self._next_line_id(), claim_id="", line_number=i,
                                   procedure_code=procedure, revenue_code=revenue,
                                   diagnosis_code_pointer=list(ptr), units=units, unit_charge=uc,
                                   line_charge=lc))

        total = round(total, 2)
        control = self._next_control_number()
        interchange = self._next_interchange(control)
        cid = self._next_claim_id()
        for ln in lines:
            ln.claim_id = cid

        payer_obj = self.config.payers[payer_id]
        pdays = payer_obj.timely_filing_days
        for r in self.config.payer_rules.values():
            if r.payer_id == payer_id and r.category == "timely_filing" and r.window_days is not None:
                pdays = r.window_days
                break
        tf_due = self._add_days(date_of_service_to, pdays)

        claim = Claim(claim_id=cid, control_number=control, interchange_control_number=interchange,
                      claim_type=claim_type, provider_id=provider_id, payer_id=payer_id,
                      subscriber_ref=subscriber_ref, patient_ref=patient_ref,
                      date_of_service_from=date_of_service_from, date_of_service_to=date_of_service_to,
                      receipt_date=receipt_date, diagnoses=list(diagnoses),
                      total_charge_amount=total, status="intake", edit_flag=None,
                      timely_filing_due_date=tf_due,
                      created_at=_now_iso(self.config), updated_at=_now_iso(self.config))
        self.config.claims[cid] = claim
        for ln in lines:
            self.config.lines[ln.line_id] = ln
        self._log_event(cid, "claim_intaked", cid)
        out = claim.model_dump()
        out["lines"] = [ln.model_dump() for ln in lines]
        return out

    def _claim_lines(self, claim_id):
        if claim_id not in self.config.claims:
            return {}
        return {lid: ln for lid, ln in self.config.lines.items() if ln.claim_id == claim_id}

    # ---- Scrub / update / void -------------------------------------------

    @tool
    def run_claim_edits(self, claim_id: str) -> dict:
        """Apply front-end and payer-edit rules to a claim in scrubbing state.

        Args:
            claim_id: Claim PK.

        Returns:
            The edit report.
        """
        claim = self.config.claims.get(claim_id)
        if not claim:
            return {"error": {"code": "CLAIM_NOT_FOUND", "severity": "reject", "message": f"No claim {claim_id}."}}
        if claim.status not in ("intake", "scrubbing"):
            return {"error": {"code": "CLAIM_NOT_IN_SCRUBBING", "severity": "reject",
                              "message": f"Claim {claim_id} is not in scrubbing status.", "control_number": claim.control_number}}
        claim.status = "scrubbing"
        findings = []
        rejected = False
        for rid in sorted(self.config.payer_rules.keys()):
            rule = self.config.payer_rules[rid]
            if rule.payer_id != claim.payer_id:
                continue
            msg = None
            line_id = None
            if rule.category == "frontend":
                for ln in self._claim_lines(claim_id).values():
                    if not ln.procedure_code:
                        msg = f"Procedure code missing on line {ln.line_number}."
                        line_id = ln.line_id
                        break
            elif rule.category == "diagnosis":
                if rule.trigger == "diagnosis_invalid_for_place_of_service" and claim.diagnoses:
                    invalid = {"J06.9", "B34.9", "Z00.00", "R51.9", "J45.909"}
                    for d in claim.diagnoses:
                        if d in invalid:
                            msg = f"Diagnosis {d} invalid for place of service."
                            break
            elif rule.category == "timely_filing":
                if rule.trigger == "service_outside_timely_filing_window":
                    dos = _parse_date(claim.date_of_service_to)
                    due = _parse_date(claim.timely_filing_due_date)
                    if dos > due:
                        msg = "Service date exceeds timely filing window."
            elif rule.category == "coverage":
                if rule.trigger == "benefit_not_active":
                    msg = "Benefit not active at DOS."
            if msg:
                findings.append(ReportFinding(rule_id=rule.rule_id, category=rule.category,
                                              trigger=rule.trigger, action=rule.action, line_id=line_id, message=msg))
                if rule.action == "reject":
                    rejected = True

        claim.edit_flag = "flagged" if rejected else "clean"
        claim.status = "edited"
        claim.updated_at = _now_iso(self.config)
        self._log_event(claim_id, "claim_scubbed", claim_id)
        return {
            "claim_id": claim_id,
            "clean": not rejected,
            "edits": [f.model_dump() for f in findings],
            "edit_flag": claim.edit_flag,
            "status": claim.status,
        }

    @tool
    def update_claim(self, claim_id: str, changes: dict, reason: str) -> dict:
        """Correct a flagged claim before forwarding, re-running edits.

        Args:
            claim_id: Claim PK.
            changes: Header fields and/or service_lines to replace.
            reason: Correction reason.

        Returns:
            The updated Claim.
        """
        claim = self.config.claims.get(claim_id)
        if not claim:
            return {"error": {"code": "CLAIM_NOT_FOUND", "severity": "reject", "message": f"No claim {claim_id}."}}
        if claim.status in ("forwarded", "acknowledged", "pending", "adjudicated", "remitted", "denied", "reversed"):
            return {"error": {"code": "CLAIM_ALREADY_FORWARDED", "severity": "reject",
                              "message": f"Claim {claim_id} has already been forwarded and cannot be corrected.",
                              "control_number": claim.control_number}}

        for k, v in changes.items():
            if k == "service_lines":
                continue
            if hasattr(claim, k) and k not in ("claim_id", "control_number", "interchange_control_number", "provider_id", "payer_id"):
                setattr(claim, k, v)
        if "service_lines" in changes and changes["service_lines"]:
            new_lines = {}
            for i, sl in enumerate(changes["service_lines"], start=1):
                procedure = sl.get("procedure_code", "")
                revenue = sl.get("revenue_code")
                ptr = sl.get("diagnosis_code_pointer", [])
                units = float(sl.get("units", 1))
                uc = float(sl.get("unit_charge", 0))
                lc = round(units * uc, 2)
                lid = self._next_line_id()
                new_lines[lid] = ClaimLine(line_id=lid, claim_id=claim_id, line_number=i,
                                           procedure_code=procedure, revenue_code=revenue,
                                           diagnosis_code_pointer=list(ptr), units=units, unit_charge=uc, line_charge=lc)
            old_lids = [lid for lid, ln in self.config.lines.items() if ln.claim_id == claim_id]
            for ol in old_lids:
                del self.config.lines[ol]
            for lid, nl in new_lines.items():
                self.config.lines[lid] = nl
            claim.total_charge_amount = round(sum(l.line_charge for l in new_lines.values()), 2)

        claim.status = "scrubbing"
        claim.updated_at = _now_iso(self.config)
        self._log_event(claim_id, "claim_updated", reason)
        updated = self._apply_edits_for_update(claim)
        out = updated.model_dump()
        out["lines"] = [ln.model_dump() for ln in sorted(self._claim_lines(claim_id).values(), key=lambda x: x.line_number)]
        return out

    def _apply_edits_for_update(self, claim):
        rejected = False
        for rid in sorted(self.config.payer_rules.keys()):
            rule = self.config.payer_rules[rid]
            if rule.payer_id != claim.payer_id:
                continue
            msg = None
            if rule.category == "frontend":
                for ln in self._claim_lines(claim.claim_id).values():
                    if not ln.procedure_code:
                        msg = True
                        break
            elif rule.category == "diagnosis":
                invalid = {"J06.9", "B34.9", "Z00.00", "R51.9", "J45.909"}
                for d in claim.diagnoses:
                    if d in invalid:
                        msg = True
                        break
            elif rule.category == "timely_filing":
                dos = _parse_date(claim.date_of_service_to)
                due = _parse_date(claim.timely_filing_due_date)
                if dos > due:
                    msg = True
            elif rule.category == "coverage":
                msg = True
            if msg and rule.action == "reject":
                rejected = True
        claim.edit_flag = "flagged" if rejected else "clean"
        claim.status = "edited"
        claim.updated_at = _now_iso(self.config)
        return claim

    @tool
    def void_claim(self, claim_id: str, reason: str) -> dict:
        """Void a draft claim to reversed, or reverse a paid claim by emitting a reversal ERA.

        Args:
            claim_id: Claim PK.
            reason: Void/reversal reason.

        Returns:
            The updated Claim (plus reversal RemittanceAdvice when applicable).
        """
        claim = self.config.claims.get(claim_id)
        if not claim:
            return {"error": {"code": "CLAIM_NOT_FOUND", "severity": "reject", "message": f"No claim {claim_id}."}}
        if claim.status == "reversed":
            return {"error": {"code": "CLAIM_ALREADY_VOIDED", "severity": "reject",
                              "message": f"Claim {claim_id} is already voided.", "control_number": claim.control_number}}
        rem = None
        if claim.status in ("paid", "remitted", "adjudicated"):
            rid = self._next_remittance_id()
            payer = self.config.payers.get(claim.payer_id)
            method = payer.remittance_method if payer else "electronically_remit"
            if method in ("electronically_remit", "direct_deposit"):
                pm = "electronic"
            else:
                pm = "check"
            rem = RemittanceAdvice(remittance_id=rid, control_number=f"RV-{self._seq('revcontrol')}",
                                   payer_id=claim.payer_id, provider_id=claim.provider_id, claim_id=claim_id,
                                   payer_claim_control_number=claim.control_number,
                                   total_claim_charge=claim.total_charge_amount,
                                   total_payer_payment=claim.total_paid_amount if claim.total_paid_amount is not None else claim.total_charge_amount,
                                   claim_status="reversed", refund_indicator=True, payment_method=pm,
                                   paid_at=_today(self.config), posted_at=_now_iso(self.config))
            self.config.remittances[rid] = rem
            self._log_event(claim_id, "claim_reversed", rid)
        else:
            self._log_event(claim_id, "claim_voided", claim_id)
        claim.status = "reversed"
        claim.updated_at = _now_iso(self.config)
        out = claim.model_dump()
        if rem:
            out["remittance"] = {"remittance_id": rem.remittance_id, "claim_status": rem.claim_status,
                                 "refund_indicator": rem.refund_indicator, "total_claim_charge": rem.total_claim_charge,
                                 "total_payer_payment": rem.total_payer_payment}
        return out

    # ---- Forward / acknowledge -------------------------------------------

    @tool
    def forward_claim_to_payer(self, claim_id: str, submit_immediately: bool = True) -> dict:
        """Submit the validated claim to the payer (837 transmission).

        Args:
            claim_id: Claim PK.
            submit_immediately: If true transmits now.

        Returns:
            Claim with forwarded_at, status, and acknowledgement due date.
        """
        claim = self.config.claims.get(claim_id)
        if not claim:
            return {"error": {"code": "CLAIM_NOT_FOUND", "severity": "reject", "message": f"No claim {claim_id}."}}
        prov = self.config.providers.get(claim.provider_id)
        if prov and prov.status == "suspended":
            return {"error": {"code": "PROVIDER_SUSPENDED", "severity": "reject",
                              "message": f"Provider {claim.provider_id} is suspended; cannot forward.",
                              "control_number": claim.control_number}}
        payer = self.config.payers.get(claim.payer_id)
        if payer and payer.status == "inactive":
            return {"error": {"code": "PAYER_INACTIVE", "severity": "reject", "message": f"Payer {claim.payer_id} is inactive."}}
        if payer and payer.claim_enrollment == "paper":
            return {"error": {"code": "PAYER_CLAIM_ENROLLMENT_PAPER", "severity": "reject",
                              "message": f"Payer {claim.payer_id} only accepts paper claims; cannot forward electronically.",
                              "segment_ref": "ISA*ZZ*ZZ102345678", "control_number": claim.control_number}}
        if claim.status != "edited" or claim.edit_flag != "clean":
            return {"error": {"code": "CLAIM_NOT_EDITED", "severity": "reject",
                              "message": f"Claim {claim_id} is not in edited/clean status.", "control_number": claim.control_number}}
        dos = _parse_date(claim.date_of_service_to)
        tf_due = _parse_date(claim.timely_filing_due_date)
        if dos > tf_due:
            return {"error": {"code": "CLAIM_NOT_EDITED", "severity": "reject",
                              "message": "Timely filing window has passed; cannot forward.", "control_number": claim.control_number}}
        today = _today(self.config)
        if _parse_date(today) > tf_due:
            return {"error": {"code": "CLAIM_NOT_EDITED", "severity": "reject",
                              "message": "Timely filing window has passed at today; cannot forward.", "control_number": claim.control_number}}
        if not submit_immediately:
            return {"error": {"code": "CLAIM_NOT_EDITED", "severity": "reject", "message": "submit_immediately=false not supported."}}
        claim.status = "forwarded"
        claim.edit_flag = "clean"
        claim.forwarded_at = _now_iso(self.config)
        claim.updated_at = _now_iso(self.config)
        self._log_event(claim_id, "claim_forwarded", claim_id)
        due = self._add_days(claim.forwarded_at[:10], self.config.profile.acknowledgement_interval_days)
        return {"claim_id": claim_id, "status": "forwarded", "edit_flag": "clean",
                "forwarded_at": claim.forwarded_at,
                "next": {"obligation": "acknowledgment_due", "due_at": due, "status": self._deadline_status(due, _today(self.config))}}

    # ---- Read claims ------------------------------------------------------

    @tool
    def get_claim(self, claim_id: str) -> dict:
        """Read the full claim with lines and linked records.

        Args:
            claim_id: Claim PK.

        Returns:
            Complete claim object.
        """
        claim = self.config.claims.get(claim_id)
        if not claim:
            return {"error": {"code": "CLAIM_NOT_FOUND", "severity": "reject", "message": f"No claim {claim_id}."}}
        out = claim.model_dump()
        out["lines"] = [ln.model_dump() for ln in sorted(self._claim_lines(claim_id).values(), key=lambda x: x.line_number)]
        out["acknowledgment"] = claim.acknowledgment.model_dump() if claim.acknowledgment else None
        rem_ids = [r.remittance_id for r in self.config.remittances.values() if r.claim_id == claim_id]
        den_ids = [d.denial_id for d in self.config.denials.values() if d.claim_id == claim_id]
        inq_ids = [i.inquiry_id for i in self.config.inquiries.values() if i.claim_id == claim_id]
        out["remittance_ids"] = sorted(rem_ids)
        out["denial_ids"] = sorted(den_ids)
        out["inquiry_ids"] = sorted(inq_ids)
        return out

    @tool
    def list_claims(self, payer_id: Optional[str] = None, provider_id: Optional[str] = None,
                    status: Optional[str] = None, claim_type: Optional[str] = None,
                    service_date_from: Optional[str] = None, service_date_to: Optional[str] = None,
                    edit_flag: Optional[str] = None, limit: int = 20, page_token: Optional[str] = None) -> dict:
        """Work-queue read of claims with the next clock obligation per row.

        Args:
            payer_id: Filter by payer.
            provider_id: Filter by provider.
            status: Filter by claim status.
            claim_type: Filter by claim type.
            service_date_from: Filter service start date.
            service_date_to: Filter service end date.
            edit_flag: Filter by clean | flagged.
            limit: Page size.
            page_token: Pagination token.

        Returns:
            Paged claim envelope.
        """
        today = _today(self.config)
        all_ids = sorted(self.config.claims.keys())
        idx = 0
        if page_token:
            try:
                idx = int(page_token)
            except ValueError:
                idx = 0
        items = []
        n = 0
        for cid in all_ids[idx:]:
            claim = self.config.claims[cid]
            if payer_id and claim.payer_id != payer_id:
                continue
            if provider_id and claim.provider_id != provider_id:
                continue
            if status and claim.status != status:
                continue
            if claim_type and claim.claim_type != claim_type:
                continue
            if service_date_from and claim.date_of_service_from < service_date_from:
                continue
            if service_date_to and claim.date_of_service_to > service_date_to:
                continue
            if edit_flag and claim.edit_flag != edit_flag:
                continue
            row = {"claim_id": claim.claim_id, "status": claim.status,
                   "edit_flag": claim.edit_flag, "forwarded_at": claim.forwarded_at}
            row["next"] = self._next_obligation(claim)
            items.append(row)
            n += 1
            if n >= limit:
                return {"items": items, "next_page_token": str(idx + n), "total_results": n}
        return {"items": items, "next_page_token": None, "total_results": n}

    def _next_obligation(self, claim):
        today = _today(self.config)
        if claim.forwarded_at and not claim.acknowledgment:
            due = self._add_days(claim.forwarded_at[:10], self.config.profile.acknowledgement_interval_days)
            return {"obligation": "acknowledgment_due", "due_at": due, "status": self._deadline_status(due, today)}
        for inq_id in sorted(self.config.inquiries.keys()):
            inq = self.config.inquiries[inq_id]
            if inq.claim_id == claim.claim_id and inq.response is None:
                due = self._add_days(inq.submitted_at[:10], self.config.profile.status_response_days)
                return {"obligation": "status_response", "due_at": due, "status": self._deadline_status(due, today)}
        for d in self.config.denials.values():
            if d.claim_id == claim.claim_id and d.status == "open":
                return {"obligation": "appeal_due", "due_at": d.appeal_due_date, "status": self._deadline_status(d.appeal_due_date, today)}
        return {"obligation": None, "due_at": None, "status": None}

    # ---- Status inquiry ---------------------------------------------------

    @tool
    def submit_claim_status_inquiry(self, claim_id: str, reference_number: Optional[str] = None) -> dict:
        """Send the 276 status request for a forwarded claim.

        Args:
            claim_id: Claim PK.
            reference_number: Optional 276 reference.

        Returns:
            inquiry_id and response_due.
        """
        claim = self.config.claims.get(claim_id)
        if not claim:
            return {"error": {"code": "CLAIM_NOT_FOUND", "severity": "reject", "message": f"No claim {claim_id}."}}
        if claim.status not in ("forwarded", "acknowledged", "pending", "adjudicated"):
            return {"error": {"code": "CLAIM_NOT_FORWARDED", "severity": "reject",
                              "message": f"Claim {claim_id} has not been forwarded; cannot inquire.",
                              "control_number": claim.control_number}}
        iid = self._next_inquiry_id()
        inq = ClaimStatusInquiry(inquiry_id=iid, claim_id=claim_id, submitted_at=_now_iso(self.config))
        self.config.inquiries[iid] = inq
        self._log_event(claim_id, "status_inquiry_submitted", iid)
        due = self._add_days(inq.submitted_at[:10], self.config.profile.status_response_days)
        return {"inquiry_id": iid, "claim_id": claim_id, "submitted_at": inq.submitted_at, "response_due": due}

    @tool
    def receive_claim_status(self, category: str, status_code: str, status_detail: str, tracking_number: str,
                             claim_id: Optional[str] = None, inquiry_id: Optional[str] = None) -> dict:
        """Record the payer's 277 response.

        Args:
            category: 277 category code.
            status_code: 277 status code.
            status_detail: Human-readable detail.
            tracking_number: 277 tracking number.
            claim_id: Claim PK (or use inquiry_id).
            inquiry_id: Inquiry PK.

        Returns:
            The acknowledgment object with resulting claim status.
        """
        if category not in STATUS_CATEGORIES:
            cn = None
            if inquiry_id and inquiry_id in self.config.inquiries:
                c = self.config.claims.get(self.config.inquiries[inquiry_id].claim_id)
                cn = c.control_number if c else None
            if claim_id and claim_id in self.config.claims:
                cn = self.config.claims[claim_id].control_number
            return {"error": {"code": "INVALID_STATUS_CATEGORY", "severity": "reject",
                              "message": f"Unknown status category: {category}.", "control_number": cn}}
        inq = None
        if inquiry_id and inquiry_id in self.config.inquiries:
            inq = self.config.inquiries[inquiry_id]
        if inq is None and claim_id and claim_id in self.config.claims:
            for iid in sorted(self.config.inquiries.keys()):
                if self.config.inquiries[iid].claim_id == claim_id and self.config.inquiries[iid].response is None:
                    inq = self.config.inquiries[iid]
                    break
        if inq is None:
            return {"error": {"code": "CLAIM_NOT_FOUND", "severity": "reject", "message": "No active inquiry found."}}
        claim = self.config.claims[inq.claim_id]
        self._add_inquiry_response(inq, category, status_code, status_detail, tracking_number)
        claim.acknowledgment = Acknowledgement(category=category, status_code=status_code,
                                               status_detail=status_detail, tracking_number=tracking_number)
        claim.updated_at = _now_iso(self.config)
        if category == "B":
            claim.status = "edited"
            claim.edit_flag = "flagged"
            claim.forwarded_at = None
            result_status = "edited"
        elif category == "D":
            claim.status = "denied"
            result_status = "denied"
            self._ensure_denial(inq.claim_id, [], "CO-61", "Claim denied by 277.")
        elif category in ("P", "C"):
            claim.status = "adjudicated"
            result_status = "adjudicated"
        else:
            claim.status = "acknowledged"
            result_status = claim.status
        self._log_event(inq.claim_id, "status_response_received", inq.inquiry_id)
        resp = inq.response.model_dump()
        return {"inquiry_id": inq.inquiry_id, "claim_id": inq.claim_id, "response": resp,
                "claim_status": result_status}

    def _ensure_denial(self, claim_id, line_ids, reason, remarks):
        claim = self.config.claims[claim_id]
        for d in self.config.denials.values():
            if d.claim_id == claim_id and d.status == "open":
                return d
        payer = self.config.payers.get(claim.payer_id)
        days = payer.appeal_window_days if payer else 180
        due = self._add_days(_today(self.config), days)
        did = self._next_denial_id()
        den = Denial(denial_id=did, claim_id=claim_id, line_ids=list(line_ids),
                     primary_reason=reason, remarks=remarks, appeal_due_date=due)
        self.config.denials[did] = den
        self._log_event(claim_id, "denial_opened", did)
        return den

    # ---- Adjudication -----------------------------------------------------

    @tool
    def record_payer_adjudication(self, claim_id: str, claim_status: str, total_paid_amount: float,
                                  paid_at: str) -> dict:
        """Capture the payer's claim-level adjudication outcome.

        Args:
            claim_id: Claim PK.
            claim_status: paid | denied | partial | processed_as_primary.
            total_paid_amount: Net paid amount.
            paid_at: Payer payment date.

        Returns:
            The updated claim.
        """
        claim = self.config.claims.get(claim_id)
        if not claim:
            return {"error": {"code": "CLAIM_NOT_FOUND", "severity": "reject", "message": f"No claim {claim_id}."}}
        if claim.status not in ("forwarded", "acknowledged", "pending"):
            return {"error": {"code": "CLAIM_NOT_FORWARDED", "severity": "reject",
                              "message": f"Claim {claim_id} has not been forwarded; cannot adjudicate.",
                              "control_number": claim.control_number}}
        if claim_status == "denied":
            claim.status = "denied"
            claim.total_paid_amount = 0.0
            self._ensure_denial(claim_id, [], "CO-61", "Claim denied at adjudication.")
        else:
            claim.status = "adjudicated"
            claim.total_paid_amount = total_paid_amount
        claim.updated_at = _now_iso(self.config)
        self._log_event(claim_id, "claim_adjudicated", claim_id)
        out = claim.model_dump()
        out["claim_status"] = claim_status
        den = next((d for d in self.config.denials.values() if d.claim_id == claim_id and d.status == "open"), None)
        out["denial"] = den.model_dump() if den else None
        return out

    # ---- Remittance -------------------------------------------------------

    @tool
    def post_remittance(self, claim_id: str, control_number: str, payer_claim_control_number: str,
                        total_claim_charge: float, total_payer_payment: float, claim_status: str,
                        payment_method: str, paid_at: str, adjustments: list) -> dict:
        """Post the 835 ERA.

        Args:
            claim_id: Claim PK.
            control_number: X12 835 control number.
            payer_claim_control_number: Payer claim reference.
            total_claim_charge: Claim charge.
            total_payer_payment: Net paid amount.
            claim_status: paid | denied | partial | processed_as_primary.
            payment_method: electronic | check.
            paid_at: Payer payment date.
            adjustments: Array of {group_code, reason_code, amount, remark_codes[], claim_line_id?, quantity?}.

        Returns:
            The RemittanceAdvice.
        """
        claim = self.config.claims.get(claim_id)
        if not claim:
            return {"error": {"code": "CLAIM_NOT_FOUND", "severity": "reject", "message": f"No claim {claim_id}."}}
        if claim.status not in ("forwarded", "acknowledged", "pending", "adjudicated", "remitted"):
            return {"error": {"code": "CLAIM_NOT_FORWARDED", "severity": "reject",
                              "message": f"Claim {claim_id} has not been forwarded; cannot post remittance.",
                              "control_number": claim.control_number}}
        if not isinstance(adjustments, list) or not all(isinstance(a, dict) for a in adjustments):
            return {"error": {"code": "MIN_ONE_SERVICE_LINE", "severity": "reject", "message": "adjustments must be a list of objects."}}
        if claim_status not in ("paid", "denied", "partial", "processed_as_primary"):
            return {"error": {"code": "INVALID_STATUS_CATEGORY", "severity": "reject", "message": f"Invalid claim_status {claim_status}."}}
        if payment_method not in ("electronic", "check"):
            return {"error": {"code": "INVALID_STATUS_CATEGORY", "severity": "reject", "message": f"Invalid payment_method {payment_method}."}}
        if total_payer_payment < 0:
            return {"error": {"code": "INVALID_STATUS_CATEGORY", "severity": "reject", "message": "total_payer_payment must be non-negative."}}
        try:
            _parse_date(paid_at)
        except (ValueError, TypeError):
            return {"error": {"code": "INVALID_STATUS_CATEGORY", "severity": "reject", "message": f"Invalid paid_at date {paid_at}."}}
        for rid in self.config.remittances:
            r = self.config.remittances[rid]
            if r.control_number == control_number and r.claim_id == claim_id and not r.refund_indicator:
                return {"error": {"code": "REMITTANCE_ALREADY_POSTED", "severity": "reject",
                                  "message": f"Remittance control number {control_number} already posted for claim {claim_id}."}}
        lines = self._claim_lines(claim_id)
        for adj in adjustments:
            g = adj.get("group_code")
            if g not in GROUP_CODES:
                return {"error": {"code": "INVALID_STATUS_CATEGORY", "severity": "reject", "message": f"Invalid group_code {g}."}}
            if adj.get("amount", 0) < 0:
                return {"error": {"code": "INVALID_STATUS_CATEGORY", "severity": "reject", "message": "Adjustment amount must be non-negative."}}
            lc_id = adj.get("claim_line_id")
            if lc_id and lc_id in lines:
                line = lines[lc_id]
                if adj.get("amount", 0) + line.line_adjustment_total > line.line_charge + 1e-9:
                    return {"error": {"code": "ADJUSTMENT_EXCEEDS_LINE_CHARGE", "severity": "reject",
                                      "message": f"Claim adjustment amount exceeds the line charge for {lc_id}.",
                                      "segment_ref": f"CAS*{adj.get('group_code')}*{adj.get('reason_code')}",
                                      "control_number": claim.control_number}}
        for adj in adjustments:
            q = adj.get("quantity")
            if q is not None and q < 0:
                return {"error": {"code": "INVALID_STATUS_CATEGORY", "severity": "reject", "message": "quantity must be non-negative."}}
        total_adj = sum(a.get("amount", 0) for a in adjustments if not a.get("claim_line_id"))
        if total_adj > total_claim_charge + 1e-9:
            return {"error": {"code": "ADJUSTMENT_EXCEEDS_CHARGE", "severity": "reject",
                              "message": "Claim adjustment total exceeds claim charge.",
                              "segment_ref": "CAS", "control_number": claim.control_number}}

        rid = self._next_remittance_id()
        rem = RemittanceAdvice(remittance_id=rid, control_number=control_number,
                               payer_id=claim.payer_id, provider_id=claim.provider_id, claim_id=claim_id,
                               payer_claim_control_number=payer_claim_control_number,
                               total_claim_charge=total_claim_charge,
                               total_payer_payment=total_payer_payment, claim_status=claim_status,
                               refund_indicator=False, payment_method=payment_method,
                               paid_at=paid_at, posted_at=_now_iso(self.config))
        self.config.remittances[rid] = rem

        denied_lines = []
        for adj in adjustments:
            aid = self._next_adjustment_id()
            a = RemittanceAdjustment(adjustment_id=aid, remittance_id=rid,
                                     claim_line_id=adj.get("claim_line_id"),
                                     group_code=adj.get("group_code"), reason_code=adj.get("reason_code"),
                                     adjustment_amount=adj.get("amount", 0),
                                     remark_codes=list(adj.get("remark_codes", [])),
                                     quantity=adj.get("quantity"))
            self.config.adjustments[aid] = a
            if a.claim_line_id and a.claim_line_id in lines:
                line = lines[a.claim_line_id]
                line.line_adjustment_total = round(line.line_adjustment_total + a.adjustment_amount, 2)
                if a.adjustment_amount >= line.line_charge - 1e-9:
                    line.line_status = "denied"
                    denied_lines.append(a.claim_line_id)
                else:
                    line.line_status = "partial"

        claim.status = "remitted"
        if claim_status != "denied":
            claim.total_paid_amount = total_payer_payment
        claim.updated_at = _now_iso(self.config)
        self._log_event(claim_id, "remittance_posted", rid)

        if claim_status == "denied":
            self._ensure_denial(claim_id, list(denied_lines), "CO-61", "Claim denied in ERA.")
        elif denied_lines:
            self._ensure_denial(claim_id, denied_lines, "CO-61", "Line(s) denied in ERA.")

        out = rem.model_dump()
        out["adjustments"] = [self.config.adjustments[aid].model_dump() for aid in sorted(self.config.adjustments)
                              if self.config.adjustments[aid].remittance_id == rid]
        return out

    @tool
    def record_line_adjustment(self, remittance_id: str, claim_line_id: str, group_code: str,
                               reason_code: str, amount: float, remark_codes: list, quantity: float) -> dict:
        """Post a line-level CARC adjustment after the ERA.

        Args:
            remittance_id: Remittance PK.
            claim_line_id: Line PK.
            group_code: CO | PR | OA | PI.
            reason_code: CARC code.
            amount: Adjustment amount.
            remark_codes: RARC codes.
            quantity: Service quantity.

        Returns:
            The adjustment and updated line totals.
        """
        rem = self.config.remittances.get(remittance_id)
        if not rem:
            return {"error": {"code": "REMITTANCE_NOT_FOUND", "severity": "reject", "message": f"No remittance {remittance_id}."}}
        claim = self.config.claims.get(rem.claim_id)
        if not claim:
            return {"error": {"code": "CLAIM_NOT_FOUND", "severity": "reject", "message": "No claim for remittance."}}
        lines = self._claim_lines(rem.claim_id)
        line = lines.get(claim_line_id)
        if not line:
            return {"error": {"code": "CLAIM_NOT_FOUND", "severity": "reject", "message": f"No line {claim_line_id}."}}
        if group_code not in GROUP_CODES:
            return {"error": {"code": "INVALID_STATUS_CATEGORY", "severity": "reject", "message": f"Invalid group_code {group_code}."}}
        if amount < 0:
            return {"error": {"code": "INVALID_STATUS_CATEGORY", "severity": "reject", "message": "amount must be non-negative."}}
        if quantity is not None and quantity < 0:
            return {"error": {"code": "INVALID_STATUS_CATEGORY", "severity": "reject", "message": "quantity must be non-negative."}}
        if amount + line.line_adjustment_total > line.line_charge + 1e-9:
            return {"error": {"code": "ADJUSTMENT_EXCEEDS_LINE_CHARGE", "severity": "reject",
                              "message": f"Claim adjustment amount exceeds the line charge for {claim_line_id}.",
                              "segment_ref": f"CAS*{group_code}*{reason_code}",
                              "control_number": claim.control_number}}
        # Keep the ERA reconcilable: cumulative adjustments across all lines on
        # this remittance must not exceed the claim charge minus the net payment.
        existing = sum(a.adjustment_amount for a in self.config.adjustments.values()
                       if a.remittance_id == remittance_id)
        charge = rem.total_claim_charge
        net = rem.total_payer_payment
        if existing + amount > charge - net + 1e-9:
            return {"error": {"code": "ADJUSTMENT_EXCEEDS_CHARGE", "severity": "reject",
                              "message": "Adjustment total would exceed the claim charge net of payment.",
                              "segment_ref": f"CAS*{group_code}*{reason_code}",
                              "control_number": claim.control_number}}
        aid = self._next_adjustment_id()
        a = RemittanceAdjustment(adjustment_id=aid, remittance_id=remittance_id, claim_line_id=claim_line_id,
                                 group_code=group_code, reason_code=reason_code, adjustment_amount=amount,
                                 remark_codes=list(remark_codes), quantity=quantity)
        self.config.adjustments[aid] = a
        line.line_adjustment_total = round(line.line_adjustment_total + amount, 2)
        if line.line_adjustment_total >= line.line_charge - 1e-9:
            line.line_status = "denied"
        else:
            line.line_status = "partial"
        self._log_event(rem.claim_id, "line_adjustment_posted", aid)
        out = a.model_dump()
        out["line"] = {"line_id": line.line_id, "line_adjustment_total": line.line_adjustment_total,
                       "line_status": line.line_status}
        return out

    @tool
    def get_remittance(self, remittance_id: str) -> dict:
        """Read a RemittanceAdvice and its adjustments.

        Args:
            remittance_id: Remittance PK.

        Returns:
            Remittance with nested adjustments.
        """
        rem = self.config.remittances.get(remittance_id)
        if not rem:
            return {"error": {"code": "REMITTANCE_NOT_FOUND", "severity": "reject", "message": f"No remittance {remittance_id}."}}
        out = rem.model_dump()
        adjs = [self.config.adjustments[aid].model_dump() for aid in sorted(self.config.adjustments)
                if self.config.adjustments[aid].remittance_id == remittance_id]
        out["adjustments"] = adjs
        return out

    @tool
    def list_remittances(self, payer_id: Optional[str] = None, provider_id: Optional[str] = None,
                         claim_id: Optional[str] = None, paid_after: Optional[str] = None, limit: int = 20) -> dict:
        """Queue read of ERAs by filters.

        Args:
            payer_id: Filter by payer.
            provider_id: Filter by provider.
            claim_id: Filter by claim.
            paid_after: Filter by paid_at date.
            limit: Page size.

        Returns:
            Paged remittance list.
        """
        items = []
        for rid in sorted(self.config.remittances.keys()):
            r = self.config.remittances[rid]
            if payer_id and r.payer_id != payer_id:
                continue
            if provider_id and r.provider_id != provider_id:
                continue
            if claim_id and r.claim_id != claim_id:
                continue
            if paid_after and r.paid_at < paid_after:
                continue
            items.append({"remittance_id": r.remittance_id, "claim_id": r.claim_id,
                          "claim_status": r.claim_status, "total_payer_payment": r.total_payer_payment,
                          "paid_at": r.paid_at})
        items = items[:limit]
        return {"items": items, "total_results": len(items)}

    # ---- Denial -----------------------------------------------------------

    @tool
    def create_denial(self, claim_id: str, line_ids: list, primary_reason: str, remarks: str) -> dict:
        """Manually open a Denial over a denied claim.

        Args:
            claim_id: Claim PK.
            line_ids: Denied line ids.
            primary_reason: Combination group+code.
            remarks: Free-text notes.

        Returns:
            The created Denial.
        """
        claim = self.config.claims.get(claim_id)
        if not claim:
            return {"error": {"code": "CLAIM_NOT_FOUND", "severity": "reject", "message": f"No claim {claim_id}."}}
        if claim.status not in ("denied", "remitted", "adjudicated"):
            return {"error": {"code": "CLAIM_NOT_FOUND", "severity": "reject",
                              "message": f"Claim {claim_id} is in state {claim.status}; a denial can only be opened over a denied or remitted claim.",
                              "control_number": claim.control_number}}
        for d in self.config.denials.values():
            if d.claim_id == claim_id and d.status == "open":
                return d.model_dump()
        payer = self.config.payers.get(claim.payer_id)
        days = payer.appeal_window_days if payer else 180
        due = self._add_days(_today(self.config), days)
        did = self._next_denial_id()
        den = Denial(denial_id=did, claim_id=claim_id, line_ids=list(line_ids),
                     primary_reason=primary_reason, remarks=remarks, appeal_due_date=due)
        self.config.denials[did] = den
        self._log_event(claim_id, "denial_opened", did)
        return den.model_dump()

    @tool
    def get_denial(self, denial_id: str) -> dict:
        """Read a Denial by id.

        Args:
            denial_id: Denial PK.

        Returns:
            The denial record.
        """
        den = self.config.denials.get(denial_id)
        if not den:
            return {"error": {"code": "DENIAL_NOT_FOUND", "severity": "reject", "message": f"No denial {denial_id}."}}
        return den.model_dump()

    @tool
    def list_denials(self, claim_id: Optional[str] = None, status: Optional[str] = None,
                     due_before: Optional[str] = None, limit: int = 20) -> dict:
        """Queue read of denials.

        Args:
            claim_id: Filter by claim.
            status: open | appealed | resubmitted | closed.
            due_before: Filter by appeal_due_date before this date.
            limit: Page size.

        Returns:
            Paged denial list.
        """
        items = []
        for did in sorted(self.config.denials.keys()):
            d = self.config.denials[did]
            if claim_id and d.claim_id != claim_id:
                continue
            if status and d.status != status:
                continue
            if due_before and d.appeal_due_date >= due_before:
                continue
            items.append({"denial_id": d.denial_id, "claim_id": d.claim_id,
                          "primary_reason": d.primary_reason, "status": d.status,
                          "appeal_due_date": d.appeal_due_date})
        items = items[:limit]
        return {"items": items, "total_results": len(items)}

    @tool
    def appeal_denial(self, denial_id: str, basis: str, corrected_lines: Optional[list],
                      appeal_filed_at: Optional[str]) -> dict:
        """Advance a denial through appeal.

        Args:
            denial_id: Denial PK.
            basis: Appeal basis text.
            corrected_lines: Corrected service lines for resubmission.
            appeal_filed_at: Appeal filing date; default today.

        Returns:
            The updated Denial and any resubmitted claim.
        """
        den = self.config.denials.get(denial_id)
        if not den:
            return {"error": {"code": "DENIAL_NOT_FOUND", "severity": "reject", "message": f"No denial {denial_id}."}}
        if corrected_lines is not None and (not isinstance(corrected_lines, list) or not all(isinstance(cl, dict) for cl in corrected_lines)):
            return {"error": {"code": "MIN_ONE_SERVICE_LINE", "severity": "reject", "message": "corrected_lines must be a list of objects."}}
        if appeal_filed_at is not None:
            try:
                _parse_date(appeal_filed_at)
            except (ValueError, TypeError):
                return {"error": {"code": "INVALID_STATUS_CATEGORY", "severity": "reject", "message": f"Invalid appeal_filed_at date {appeal_filed_at}."}}
        today = _today(self.config)
        if today > den.appeal_due_date:
            den.status = "closed"
            den.resolution = den.resolution or "withdrawn"
            self._log_event(den.claim_id, "denial_missed", denial_id)
            claim = self.config.claims.get(den.claim_id)
            cn = claim.control_number if claim else None
            return {"error": {"code": "APPEAL_MISSED", "severity": "reject",
                              "message": f"Appeal due date {den.appeal_due_date} has passed; denial {denial_id} is closed as missed.",
                              "control_number": cn}}
        if den.status == "closed":
            return {"error": {"code": "DENIAL_ALREADY_CLOSED", "severity": "reject",
                              "message": f"Denial {denial_id} is already closed."}}
        if den.status in ("appealed", "resubmitted"):
            return {"error": {"code": "DENIAL_ALREADY_CLOSED", "severity": "reject",
                              "message": f"Denial {denial_id} is already appealed or resubmitted; a resubmission was already created."}}
        filed = appeal_filed_at or _now_iso(self.config)
        den.status = "appealed"
        den.appeal_filed_at = filed
        self._log_event(den.claim_id, "denial_appealed", denial_id)

        parent = self.config.claims.get(den.claim_id)
        resub = None
        if corrected_lines:
            resub = self._intake_resubmission(parent, corrected_lines, den)
            den.status = "resubmitted"
        out = den.model_dump()
        if resub:
            out["resubmitted_claim_id"] = resub.claim_id
            out["resubmitted_claim"] = {"claim_id": resub.claim_id, "status": resub.status,
                                        "resubmission_of_claim_id": resub.resubmission_of_claim_id}
        return out

    def _intake_resubmission(self, parent, corrected_lines, den):
        cid = self._next_claim_id()
        control = self._next_control_number()
        lines = []
        total = 0.0
        for i, sl in enumerate(corrected_lines, start=1):
            procedure = sl.get("procedure_code", "")
            revenue = sl.get("revenue_code")
            ptr = sl.get("diagnosis_code_pointer", [])
            units = float(sl.get("units", 1))
            uc = float(sl.get("unit_charge", 0))
            lc = round(units * uc, 2)
            total += lc
            lid = self._next_line_id()
            lines.append(ClaimLine(line_id=lid, claim_id=cid, line_number=i,
                                   procedure_code=procedure, revenue_code=revenue,
                                   diagnosis_code_pointer=list(ptr), units=units, unit_charge=uc, line_charge=lc))
        payer = self.config.payers.get(parent.payer_id)
        pdays = payer.timely_filing_days if payer else 90
        for r in self.config.payer_rules.values():
            if r.payer_id == parent.payer_id and r.category == "timely_filing" and r.window_days is not None:
                pdays = r.window_days
                break
        # The resubmission is a fresh submission: its timely filing clock restarts
        # from the resubmission receipt date (today), not the parent's DOS.
        tf_due = self._add_days(_today(self.config), pdays)
        claim = Claim(claim_id=cid, control_number=control, interchange_control_number=self._next_interchange(control),
                      claim_type=parent.claim_type, provider_id=parent.provider_id, payer_id=parent.payer_id,
                      subscriber_ref=parent.subscriber_ref, patient_ref=parent.patient_ref,
                      date_of_service_from=parent.date_of_service_from, date_of_service_to=parent.date_of_service_to,
                      receipt_date=_today(self.config), diagnoses=list(parent.diagnoses),
                      total_charge_amount=round(total, 2), status="intake", edit_flag=None,
                      timely_filing_due_date=tf_due, resubmission_of_claim_id=parent.claim_id,
                      created_at=_now_iso(self.config), updated_at=_now_iso(self.config))
        self.config.claims[cid] = claim
        for ln in lines:
            self.config.lines[ln.line_id] = ln
        self._log_event(cid, "resubmission_created", den.denial_id)
        return claim

    # ---- Deadlines / compliance ------------------------------------------

    @tool
    def list_deadlines(self, category: Optional[str] = None, subject_id: Optional[str] = None,
                       due_from: Optional[str] = None, due_to: Optional[str] = None,
                       status: Optional[str] = None, limit: int = 50) -> dict:
        """Inventory all derived dated obligations.

        Args:
            category: acknowledgment | status_response | timely_filing | appeal | era_posting.
            subject_id: Filter by subject id.
            due_from: Due date lower bound.
            due_to: Due date upper bound.
            status: met | due | at_risk | missed.
            limit: Page size.

        Returns:
            Deadline rows.
        """
        rows = self._derive_deadlines(category=category, subject_id=subject_id)
        out = []
        for r in rows:
            if due_from and r.due_at < due_from:
                continue
            if due_to and r.due_at > due_to:
                continue
            if status and r.status != status:
                continue
            out.append(r.model_dump())
        out = out[:limit]
        return {"items": out, "total_results": len(out)}

    @tool
    def check_compliance(self, claim_id: str, horizon_days: int = 30) -> dict:
        """Audit gate recomputing all clocks for a claim.

        Args:
            claim_id: Claim PK.
            horizon_days: Look-ahead horizon.

        Returns:
            Compliance report with pass/fail per check.
        """
        claim = self.config.claims.get(claim_id)
        if not claim:
            return {"error": {"code": "CLAIM_NOT_FOUND", "severity": "reject", "message": f"No claim {claim_id}."}}
        today = _today(self.config)
        checks = []
        prov = self.config.providers.get(claim.provider_id)
        checks.append(ComplianceCheck(check="provider_active", status="pass" if prov and prov.status == "active" else "fail",
                                      detail=prov.status if prov else "missing"))
        payer = self.config.payers.get(claim.payer_id)
        checks.append(ComplianceCheck(check="payer_active", status="pass" if payer and payer.status == "active" else "fail",
                                      detail=payer.status if payer else "missing"))
        if claim.forwarded_at and claim.edit_flag != "clean":
            checks.append(ComplianceCheck(check="edit_clean_before_forward", status="fail"))
        else:
            checks.append(ComplianceCheck(check="edit_clean_before_forward", status="pass"))
        if claim.forwarded_at and not claim.acknowledgment:
            due = self._add_days(claim.forwarded_at[:10], self.config.profile.acknowledgement_interval_days)
            checks.append(ComplianceCheck(check="acknowledgment_received",
                                          status="fail" if today > due else "pass",
                                          detail="Acknowledgment overdue." if today > due else "Acknowledgment pending within window."))
        else:
            checks.append(ComplianceCheck(check="acknowledgment_received", status="pass"))
        if claim.forwarded_at:
            checks.append(ComplianceCheck(check="timely_filing", status="pass"))
        else:
            checks.append(ComplianceCheck(check="timely_filing",
                                          status="pass" if today <= claim.timely_filing_due_date else "fail"))
        appeal_ok = "pass"
        for d in self.config.denials.values():
            if d.claim_id == claim_id and d.status == "open" and today > d.appeal_due_date:
                appeal_ok = "fail"
                d.status = "closed"
                d.resolution = d.resolution or "withdrawn"
        checks.append(ComplianceCheck(check="appeal_window", status=appeal_ok))
        rev_ok = "pass"
        for r in self.config.remittances.values():
            if r.claim_id == claim_id and r.refund_indicator:
                if claim.status != "reversed":
                    rev_ok = "fail"
                if abs(r.total_payer_payment - (claim.total_paid_amount or 0)) > 0.01:
                    rev_ok = "fail"
        checks.append(ComplianceCheck(check="reversal_consistency", status=rev_ok))
        rec_ok = "pass"
        for r in self.config.remittances.values():
            if r.claim_id == claim_id and not r.refund_indicator:
                adj_sum = sum(a.adjustment_amount for a in self.config.adjustments.values()
                              if a.remittance_id == r.remittance_id)
                if abs((r.total_claim_charge - adj_sum) - r.total_payer_payment) > 0.01:
                    rec_ok = "fail"
        checks.append(ComplianceCheck(check="remittance_reconciliation", status=rec_ok))

        overall = "pass" if all(c.status == "pass" for c in checks) else "fail"
        horizon = self._add_days(today, horizon_days)
        deadlines = [r.model_dump() for r in self._derive_deadlines(claim_id=claim_id) if r.due_at <= horizon]
        return {"claim_id": claim_id, "overall": overall,
                "checks": [c.model_dump() for c in checks], "deadlines": deadlines}


TOOL_CLASS = MedicalClaimClearinghouse