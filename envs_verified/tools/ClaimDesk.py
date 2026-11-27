"""ClaimDesk: Harlow Foods' benefits claim coordinator intake and case desk."""

from __future__ import annotations

from copy import deepcopy
from datetime import date, datetime, timedelta
from decimal import ROUND_HALF_UP, Decimal
from typing import Annotated, Dict, List, Literal, Optional, Union
from zoneinfo import ZoneInfo

from pydantic import BaseModel, Field

from src.utils.decorator import tool

# --- fixed plan constants -------------------------------------------------
ZONE = ZoneInfo("America/New_York")
PLAN_YEAR = 2026
PLAN_YEAR_START = date(2026, 1, 1)
PLAN_YEAR_END = date(2026, 12, 31)
FSA_SERVICE_CUTOFF = "2026-12-31"
FILING_WINDOW_DAYS = 90
DOCUMENTS_WINDOW_DAYS = 14
PAYMENT_RUN_WEEKDAY = "THURSDAY"
NEXT_PAYMENT_RUN = "2026-07-23"
CENT = Decimal("0.01")
OPENING_TIME = "2026-07-20T14:00:00+00:00"

CLAIM_STATES = ("RECEIVED", "AWAITING-DOCS", "IN-REVIEW", "DETERMINED", "PAID", "RETURNED")
OPEN_STATES = ("RECEIVED", "AWAITING-DOCS", "IN-REVIEW", "DETERMINED", "PAID")
PLAN_CODE_VALUES = ("MED-CHOICE", "FSA-HLTH", "FSA-DEP")
COVERAGE_STATUS_VALUES = ("ACTIVE", "PENDING", "TERMINATED")
DOCUMENT_OUTCOME_VALUES = ("ACCEPTED", "REJECTED")
REJECTION_REASON_VALUES = (
    "MISSING-PAGE",
    "UNREADABLE-TOTAL",
    "PROVIDER-MISMATCH",
    "SERVICE-DATE-MISMATCH",
    "NOT-ITEMIZED",
    "WRONG-EMPLOYEE",
)
CARD_STATUS_VALUES = ("POSTED", "VOIDED", "CORRECTED")
SERVICE_TYPE_VALUES = ("URGENT-CARE", "OFFICE-VISIT", "LAB", "RX", "DENTAL", "VISION")
CORRECTION_REASON_VALUES = (
    "WRONG-EMPLOYEE-NUMBER",
    "WRONG-SERVICE-DATE",
    "WRONG-PROVIDER",
    "WRONG-BILLED-AMOUNT",
    "WRONG-SERVICE-TYPE",
    "PRIOR-REIMBURSEMENT-CORRECTION",
)
RETURN_REASON_VALUES = (
    "REVIEWER-REQUESTED-DOCS",
    "EMPLOYEE-WITHDREW",
    "DUPLICATE-CLAIM",
    "SERVICE-NOT-COVERED",
)
CLOSED_RETURN_REASONS = ("EMPLOYEE-WITHDREW", "DUPLICATE-CLAIM", "SERVICE-NOT-COVERED")

ClaimState = Literal["RECEIVED", "AWAITING-DOCS", "IN-REVIEW", "DETERMINED", "PAID", "RETURNED"]
PlanCode = Literal["MED-CHOICE", "FSA-HLTH", "FSA-DEP"]
CoverageStatus = Literal["ACTIVE", "PENDING", "TERMINATED"]
DocumentOutcome = Literal["ACCEPTED", "REJECTED"]
RejectionReason = Literal[
    "MISSING-PAGE",
    "UNREADABLE-TOTAL",
    "PROVIDER-MISMATCH",
    "SERVICE-DATE-MISMATCH",
    "NOT-ITEMIZED",
    "WRONG-EMPLOYEE",
]
CardTransactionStatus = Literal["POSTED", "VOIDED", "CORRECTED"]
ServiceType = Literal["URGENT-CARE", "OFFICE-VISIT", "LAB", "RX", "DENTAL", "VISION"]
CorrectionReason = Literal[
    "WRONG-EMPLOYEE-NUMBER",
    "WRONG-SERVICE-DATE",
    "WRONG-PROVIDER",
    "WRONG-BILLED-AMOUNT",
    "WRONG-SERVICE-TYPE",
    "PRIOR-REIMBURSEMENT-CORRECTION",
]
ReturnReason = Literal[
    "REVIEWER-REQUESTED-DOCS", "EMPLOYEE-WITHDREW", "DUPLICATE-CLAIM", "SERVICE-NOT-COVERED"
]
DeterminationOutcome = Literal["APPROVED", "DENIED"]
EligibilityStanding = Literal["ACTIVE", "NOT-ACTIVE"]
DocumentsRequestReason = Literal["DOCUMENT-REQUESTED", "DOCUMENT-REJECTED"]
ClosedBy = Literal["SUBMITTED", "CLOSED"]
EventType = Literal[
    "CLAIM-RECORDED",
    "CLAIM-CORRECTED",
    "COVERAGE-READ-PINNED",
    "RECEIPT-READ-PINNED",
    "CARD-READ-PINNED",
    "PIN-SUPERSEDED",
    "PACKAGE-SUBMITTED",
    "DOCUMENTS-REQUESTED",
    "DOCUMENTS-REQUEST-CLOSED",
    "CLAIM-RETURNED",
    "DETERMINATION-READ",
    "PAYMENT-READ",
]

# --- helpers --------------------------------------------------------------


def _err(code: str, message: str, field: Optional[str] = None) -> dict:
    body = {"code": code, "message": message}
    if field is not None:
        body["field"] = field
    return {"error": body}


def _parse_instant(value: str, field: str = "instant") -> datetime:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{field} must be an ISO-8601 instant string with a UTC offset")
    text = value.strip()
    try:
        parsed = datetime.fromisoformat(text[:-1] + "+00:00" if text.endswith("Z") else text)
    except ValueError as exc:
        raise ValueError(f"{field} {value!r} is not an ISO-8601 instant") from exc
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise ValueError(f"{field} {value!r} must carry a UTC offset")
    return parsed


def _parse_calendar_date(value: str, field: str = "date") -> date:
    if not isinstance(value, str):
        raise ValueError(f"{field} must be a YYYY-MM-DD calendar date")
    try:
        parsed = date.fromisoformat(value)
    except ValueError as exc:
        raise ValueError(f"{field} {value!r} is not a YYYY-MM-DD calendar date") from exc
    if parsed.isoformat() != value:
        raise ValueError(f"{field} {value!r} must be a zero-padded YYYY-MM-DD calendar date")
    return parsed


def _local_date_of(instant: str) -> date:
    return _parse_instant(instant).astimezone(ZONE).date()


def _cents_of(value: Union[int, float], field: str = "amount") -> int:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(f"{field} must be a JSON number of US dollars")
    amount = Decimal(str(value))
    if not amount.is_finite():
        raise ValueError(f"{field} must be a finite number")
    quantized = amount.quantize(CENT, rounding=ROUND_HALF_UP)
    if amount != quantized:
        raise ValueError(f"{field} must be recorded to the cent (at most two decimals)")
    return int(quantized * 100)


def _amount_from_cents(cents: int) -> float:
    return float(Decimal(cents) / Decimal(100))


def _filing_deadline(service_date: str) -> str:
    return (_parse_calendar_date(service_date) + timedelta(days=FILING_WINDOW_DAYS)).isoformat()


def _default_due_date(local_today: date) -> str:
    return (local_today + timedelta(days=DOCUMENTS_WINDOW_DAYS)).isoformat()


def _standing(
    coverage_status: str,
    effective: str,
    termination: Optional[str],
    service_date: str,
    plan_codes: List[str],
) -> str:
    if coverage_status != "ACTIVE":
        return "NOT-ACTIVE"
    if "FSA-HLTH" not in plan_codes:
        return "NOT-ACTIVE"
    if _parse_calendar_date(effective) > _parse_calendar_date(service_date):
        return "NOT-ACTIVE"
    if termination is not None and _parse_calendar_date(termination) <= _parse_calendar_date(service_date):
        return "NOT-ACTIVE"
    return "ACTIVE"


def _next_reference(state: "ClaimDeskState", attr: str, prefix: str, width: int, taken) -> str:
    seq = int(getattr(state, attr)) + 1
    while True:
        reference = f"{prefix}{seq:0{width}d}"
        if reference not in taken:
            break
        seq += 1
    setattr(state, attr, seq)
    return reference


def _add_event(
    state: "ClaimDeskState",
    claim_reference: str,
    event_type: str,
    occurred_at: str,
    reason_code: Optional[str],
    changed_fields: List[str],
    summary: str,
) -> str:
    event_id = _next_reference(state, "event_seq", f"EVT-{PLAN_YEAR}-", 6, state.claim_events)
    state.claim_events[event_id] = ClaimEvent(
        event_id=event_id,
        claim_reference=claim_reference,
        event_type=event_type,
        occurred_at=occurred_at,
        local_date=_local_date_of(occurred_at).isoformat(),
        reason_code=reason_code,
        changed_fields=list(changed_fields),
        summary=summary,
    )
    return event_id


# --- models ---------------------------------------------------------------


class ClaimVersion(BaseModel):
    claim_reference: str = Field(description="Claim this version belongs to.")
    version_number: int = Field(ge=1, description="1-based version number for the claim.")
    supersedes_version: Optional[int] = Field(default=None, description="Version this one replaces.")
    employee_number: int = Field(description="Employee number as recorded in this version.")
    employee_display_name: str = Field(description="Claimant name as recorded in this version.")
    plan_year: int = Field(description="Plan year as recorded in this version.")
    plan_code: PlanCode = Field(description="Plan code as recorded in this version.")
    service_date: str = Field(description="America/New_York service date as recorded.")
    provider_name: str = Field(description="Provider as recorded in this version.")
    billed_amount: float = Field(ge=0, description="Billed USD amount as recorded.")
    service_type: ServiceType = Field(description="Section 213(d) expense type.")
    prior_reimbursement_declared: bool = Field(description="Employee prior-reimbursement declaration.")
    reason_code: Optional[CorrectionReason] = Field(default=None, description="Correction reason, null for version 1.")
    recorded_at: str = Field(description="Instant this version was recorded, with offset.")
    superseded: bool = Field(default=False, description="True once a later version exists.")


class CoverageRead(BaseModel):
    coverage_read_reference: str = Field(description="ClaimDesk pin reference, COV-<plan_year>-<sequence>.")
    coverage_version: str = Field(description="CoverageBook enrollment version this pin mirrors.")
    claim_reference: str = Field(description="Claim this read is pinned to.")
    claim_version: int = Field(ge=1, description="Claim version the pin was assembled against.")
    employee_number: int = Field(description="Employee the standing answers for.")
    plan_year: int = Field(description="Plan year of the enrollment version.")
    service_date: str = Field(description="The single service date this read answers.")
    plan_codes: List[PlanCode] = Field(default_factory=list, description="Plan codes on the enrollment.")
    coverage_status: CoverageStatus = Field(description="ACTIVE, PENDING or TERMINATED.")
    coverage_effective_date: str = Field(description="Coverage effective date.")
    termination_date: Optional[str] = Field(default=None, description="Coverage termination date, or null.")
    health_fsa_election: float = Field(ge=0, description="Health-FSA election in USD.")
    eligibility_standing: EligibilityStanding = Field(description="ACTIVE or NOT-ACTIVE for the service date.")
    read_at: str = Field(description="Instant CoverageBook answered, with offset.")
    pinned_at: str = Field(description="Instant the coordinator pinned the read.")
    superseded: bool = Field(default=False, description="True once a later coverage read is pinned.")


class ReceiptRead(BaseModel):
    receipt_read_reference: str = Field(description="ClaimDesk pin reference, RCTR-<plan_year>-<sequence>.")
    receipt_reference: str = Field(description="ReceiptVault receipt reference.")
    claim_reference: str = Field(description="Claim this read is pinned to.")
    claim_version: int = Field(ge=1, description="Claim version the pin was assembled against.")
    outcome: DocumentOutcome = Field(description="ACCEPTED or REJECTED.")
    confirmed_provider: str = Field(description="Provider the document confirms.")
    confirmed_service_date: str = Field(description="Service date the document confirms.")
    confirmed_billed_total: float = Field(ge=0, description="Billed total the document confirms in USD.")
    file_checksum: str = Field(description="Checksum recorded by the document clerk.")
    page_count: int = Field(ge=1, description="Number of pages reviewed.")
    rejection_reason_code: Optional[RejectionReason] = Field(default=None, description="Reason when rejected.")
    reviewed_at: str = Field(description="Instant ReceiptVault reviewed the document, with offset.")
    pinned_at: str = Field(description="Instant the coordinator pinned the read.")
    superseded: bool = Field(default=False, description="True once a later receipt read is pinned.")


class CardTransaction(BaseModel):
    card_transaction_reference: str = Field(description="CardLedger transaction reference.")
    posted_date: str = Field(description="Posted date, America/New_York calendar date.")
    amount: float = Field(ge=0, description="Transaction amount in USD.")
    status: CardTransactionStatus = Field(description="POSTED, VOIDED or CORRECTED.")


class CardRead(BaseModel):
    card_read_reference: str = Field(description="ClaimDesk pin reference, CRD-<plan_year>-<sequence>.")
    claim_reference: str = Field(description="Claim this read is pinned to.")
    claim_version: int = Field(ge=1, description="Claim version the pin was assembled against.")
    employee_number: int = Field(description="Cardholder employee number.")
    provider_name: str = Field(description="Merchant the read covers.")
    service_date: str = Field(description="Service date the read covers.")
    transactions: List[CardTransaction] = Field(default_factory=list, description="Transaction lines as served.")
    posted_count: int = Field(ge=0, description="Number of POSTED lines.")
    total_posted_amount: float = Field(ge=0, description="Sum of POSTED lines only, in USD.")
    read_at: str = Field(description="Instant CardLedger answered, with offset.")
    pinned_at: str = Field(description="Instant the coordinator pinned the read.")
    superseded: bool = Field(default=False, description="True once a later card read is pinned.")


class ReviewPackage(BaseModel):
    package_reference: str = Field(description="Package identifier PKG-<plan_year>-<claim seq>-<version>.")
    package_version: int = Field(ge=1, description="1-based package version for the claim.")
    claim_reference: str = Field(description="Claim submitted.")
    claim_version: int = Field(ge=1, description="Claim version the package was assembled against.")
    coverage_read_reference: str = Field(description="Coverage pin carried to the reviewer.")
    coverage_version: str = Field(description="CoverageBook enrollment version behind that pin.")
    receipt_reference: str = Field(description="ReceiptVault receipt reference that substantiated the billed amount.")
    card_read_reference: str = Field(description="Card pin carried to the reviewer.")
    billed_amount: float = Field(ge=0, description="Billed USD amount passed forward unchanged.")
    card_total_posted: float = Field(ge=0, description="Total posted card amount passed forward unchanged.")
    submitted_at: str = Field(description="Instant of submission, with offset.")
    submission_note: Optional[str] = Field(default=None, description="Optional coordinator note.")
    superseded: bool = Field(default=False, description="True once a later package version is submitted.")


class DeterminationRead(BaseModel):
    determination_reference: str = Field(description="ReviewDesk determination reference.")
    determination_version: int = Field(ge=1, description="Determination version number as issued.")
    claim_reference: str = Field(description="Claim the determination decides.")
    package_version: int = Field(ge=1, description="Package version the determination rests on.")
    outcome: DeterminationOutcome = Field(description="APPROVED or DENIED.")
    approved_amount: float = Field(ge=0, description="Approved payout in USD as stated by the reviewer.")
    employee_review_deadline: str = Field(description="Employee review deadline, stored verbatim.")
    issued_at: str = Field(description="Instant the reviewer issued the determination, with offset.")
    read_at: str = Field(description="Instant ClaimDesk mirrored the determination.")
    superseded: bool = Field(default=False, description="True once superseded or invalidated.")


class PaymentRead(BaseModel):
    payment_reference: str = Field(description="PayoutBook payment reference.")
    claim_reference: str = Field(description="Claim paid.")
    determination_version: int = Field(ge=1, description="Determination version the payment was made against.")
    paid_amount: float = Field(ge=0, description="Amount paid in USD.")
    payment_date: str = Field(description="America/New_York calendar date the payment posted.")
    run_date: str = Field(description="Payment-run date the payment belongs to.")
    read_at: str = Field(description="Instant ClaimDesk mirrored the posted payment.")
    stale: bool = Field(default=False, description="True when the claim was re-evidenced after this payment posted.")


class DocumentsRequest(BaseModel):
    request_reference: str = Field(description="Documents request reference DRQ-<plan_year>-<sequence>.")
    claim_reference: str = Field(description="Claim the request belongs to.")
    reason_code: DocumentsRequestReason = Field(description="DOCUMENT-REQUESTED or DOCUMENT-REJECTED.")
    outstanding_documents: List[str] = Field(default_factory=list, description="Documents the employee must supply.")
    documents_due_date: str = Field(description="Chase date for the documents.")
    requested_at: str = Field(description="Instant the request was opened, with offset.")
    note: Optional[str] = Field(default=None, description="Short note recorded on the request.")
    closed_at: Optional[str] = Field(default=None, description="Instant the request was closed, or null.")
    closed_by: Optional[ClosedBy] = Field(default=None, description="SUBMITTED or CLOSED, or null while open.")


class ClaimEvent(BaseModel):
    event_id: str = Field(description="Event identifier EVT-<plan_year>-<6-digit sequence>.")
    claim_reference: str = Field(description="Claim the event belongs to.")
    event_type: EventType = Field(description="Event type code.")
    occurred_at: str = Field(description="Instant the change happened, with offset.")
    local_date: str = Field(description="America/New_York calendar date of occurred_at.")
    reason_code: Optional[str] = Field(default=None, description="Reason carried by the change, or null.")
    changed_fields: List[str] = Field(default_factory=list, description="Field names the change touched.")
    summary: str = Field(description="One-line description of the change.")


class ReimbursementClaim(BaseModel):
    claim_reference: str = Field(description="Stable claim identifier CLM-<plan_year>-<4-digit sequence>.")
    state: ClaimState = Field(description="Claim lifecycle label; never set directly by a caller.")
    current_version: int = Field(ge=1, description="Number of the current ClaimVersion.")
    employee_number: int = Field(description="Claimant employee number.")
    employee_display_name: str = Field(description="Claimant name as filed.")
    plan_year: int = Field(description="Plan year the claim is filed against.")
    plan_code: PlanCode = Field(description="Plan claimed from; FSA-HLTH only at this desk.")
    service_date: str = Field(description="Service date the claim is filed for.")
    provider_name: str = Field(description="Provider as filed.")
    billed_amount: float = Field(ge=0, description="Billed amount in USD to the cent.")
    service_type: ServiceType = Field(description="Section 213(d) expense type.")
    prior_reimbursement_declared: bool = Field(description="Employee's own prior-reimbursement statement.")
    filed_at: str = Field(description="Instant the employee filed, with offset; never changed.")
    filing_deadline: str = Field(description="service_date + 90 days, the substantive filing bar.")
    documents_request_references: List[str] = Field(default_factory=list, description="Documents requests, oldest first.")
    current_coverage_read_reference: Optional[str] = Field(default=None, description="Current coverage pin, or null.")
    current_receipt_read_reference: Optional[str] = Field(default=None, description="Current receipt pin, or null.")
    current_card_read_reference: Optional[str] = Field(default=None, description="Current card pin, or null.")
    current_package_reference: Optional[str] = Field(default=None, description="Latest review package, or null.")
    current_determination_reference: Optional[str] = Field(default=None, description="Current determination mirror, or null.")
    current_payment_reference: Optional[str] = Field(default=None, description="Current payment mirror, or null.")
    package_stale: bool = Field(default=False, description="True when a fresh package version is required.")


class ClaimDeskState(BaseModel):
    current_time: str = Field(default=OPENING_TIME, description="Current instant, ISO-8601 with offset.")
    claims: Dict[str, ReimbursementClaim] = Field(default_factory=dict, description="Claims keyed by claim reference.")
    claim_versions: Dict[str, ClaimVersion] = Field(default_factory=dict, description="Claim versions keyed by claim#version.")
    coverage_reads: Dict[str, CoverageRead] = Field(default_factory=dict, description="Coverage pins keyed by reference.")
    receipt_reads: Dict[str, ReceiptRead] = Field(default_factory=dict, description="Receipt pins keyed by reference.")
    card_reads: Dict[str, CardRead] = Field(default_factory=dict, description="Card pins keyed by reference.")
    review_packages: Dict[str, ReviewPackage] = Field(default_factory=dict, description="Review packages keyed by reference.")
    determination_reads: Dict[str, DeterminationRead] = Field(default_factory=dict, description="Determination mirrors keyed by reference.")
    payment_reads: Dict[str, PaymentRead] = Field(default_factory=dict, description="Payment mirrors keyed by reference.")
    documents_requests: Dict[str, DocumentsRequest] = Field(default_factory=dict, description="Documents requests keyed by reference.")
    claim_events: Dict[str, ClaimEvent] = Field(default_factory=dict, description="Claim event trail keyed by event id.")
    claim_seq: int = Field(default=0, ge=0, description="Last issued claim sequence number.")
    coverage_seq: int = Field(default=0, ge=0, description="Last issued coverage pin sequence number.")
    receipt_seq: int = Field(default=0, ge=0, description="Last issued receipt pin sequence number.")
    card_seq: int = Field(default=0, ge=0, description="Last issued card pin sequence number.")
    request_seq: int = Field(default=0, ge=0, description="Last issued documents request sequence number.")
    event_seq: int = Field(default=0, ge=0, description="Last issued event sequence number.")


# --- opening fixtures -----------------------------------------------------

_OPENING_HEADER = {
    "employee_number": 2481,
    "employee_display_name": "Elena Marsh",
    "plan_year": 2026,
    "plan_code": "FSA-HLTH",
    "service_date": "2026-06-29",
    "provider_name": "Riverbend Urgent Care",
    "billed_amount": 486.0,
    "service_type": "URGENT-CARE",
    "prior_reimbursement_declared": False,
}

OPENING_CLAIMS: Dict[str, dict] = {
    "CLM-2026-0001": {
        "claim_reference": "CLM-2026-0001",
        "state": "RECEIVED",
        "current_version": 1,
        **_OPENING_HEADER,
        "filed_at": "2026-07-14T10:00:00-04:00",
        "filing_deadline": "2026-09-27",
        "documents_request_references": [],
        "current_coverage_read_reference": None,
        "current_receipt_read_reference": None,
        "current_card_read_reference": None,
        "current_package_reference": None,
        "current_determination_reference": None,
        "current_payment_reference": None,
        "package_stale": False,
    }
}

OPENING_VERSIONS: Dict[str, dict] = {
    "CLM-2026-0001#1": {
        "claim_reference": "CLM-2026-0001",
        "version_number": 1,
        "supersedes_version": None,
        **_OPENING_HEADER,
        "reason_code": None,
        "recorded_at": "2026-07-14T10:00:00-04:00",
        "superseded": False,
    }
}

OPENING_EVENTS: Dict[str, dict] = {
    "EVT-2026-000001": {
        "event_id": "EVT-2026-000001",
        "claim_reference": "CLM-2026-0001",
        "event_type": "CLAIM-RECORDED",
        "occurred_at": "2026-07-14T10:00:00-04:00",
        "local_date": "2026-07-14",
        "reason_code": None,
        "changed_fields": ["claim_reference", "state"],
        "summary": "Claim CLM-2026-0001 recorded at version 1, state RECEIVED.",
    }
}

ClaimDeskState.model_rebuild()

AUTHORING_POLICY = {
    "seed": [
        "/claims",
        "/claim_versions",
        "/coverage_reads",
        "/receipt_reads",
        "/card_reads",
        "/review_packages",
        "/determination_reads",
        "/payment_reads",
        "/documents_requests",
        "/claim_events",
    ],
    "advance": [],
    "protected": [
        "/current_time",
        "/claim_seq",
        "/coverage_seq",
        "/receipt_seq",
        "/card_seq",
        "/request_seq",
        "/event_seq",
    ],
    "collections": {
        "/claims": {
            "key": "claim_reference",
            "counter": "/claim_seq",
            "counter_prefix": "CLM-2026-",
            "counter_offset": 0,
        },
        "/coverage_reads": {
            "key": "coverage_read_reference",
            "counter": "/coverage_seq",
            "counter_prefix": "COV-2026-",
            "counter_offset": 0,
        },
        "/receipt_reads": {
            "key": "receipt_read_reference",
            "counter": "/receipt_seq",
            "counter_prefix": "RCTR-2026-",
            "counter_offset": 0,
        },
        "/card_reads": {
            "key": "card_read_reference",
            "counter": "/card_seq",
            "counter_prefix": "CRD-2026-",
            "counter_offset": 0,
        },
        "/documents_requests": {
            "key": "request_reference",
            "counter": "/request_seq",
            "counter_prefix": "DRQ-2026-",
            "counter_offset": 0,
        },
        "/claim_events": {
            "key": "event_id",
            "counter": "/event_seq",
            "counter_prefix": "EVT-2026-",
            "counter_offset": 0,
            "counter_pattern": r"^EVT-2026-(\d{6})$",
        },
    },
}


# --- serializers ----------------------------------------------------------


def _current_pins(state: ClaimDeskState, claim: ReimbursementClaim):
    coverage = state.coverage_reads.get(claim.current_coverage_read_reference) if claim.current_coverage_read_reference else None
    receipt = state.receipt_reads.get(claim.current_receipt_read_reference) if claim.current_receipt_read_reference else None
    card = state.card_reads.get(claim.current_card_read_reference) if claim.current_card_read_reference else None
    return coverage, receipt, card


def _receipt_substantiates(read: ReceiptRead, claim: ReimbursementClaim) -> bool:
    return (
        read.outcome == "ACCEPTED"
        and read.confirmed_provider == claim.provider_name
        and read.confirmed_service_date == claim.service_date
        and _cents_of(read.confirmed_billed_total) == _cents_of(claim.billed_amount)
    )


def _version_payload(version: ClaimVersion) -> dict:
    return {
        "version_number": version.version_number,
        "supersedes_version": version.supersedes_version,
        "employee_number": version.employee_number,
        "employee_display_name": version.employee_display_name,
        "plan_year": version.plan_year,
        "plan_code": version.plan_code,
        "service_date": version.service_date,
        "provider_name": version.provider_name,
        "billed_amount": version.billed_amount,
        "service_type": version.service_type,
        "prior_reimbursement_declared": version.prior_reimbursement_declared,
        "reason_code": version.reason_code,
        "recorded_at": version.recorded_at,
        "superseded": version.superseded,
    }


def _coverage_payload(read: CoverageRead) -> dict:
    return {
        "coverage_read_reference": read.coverage_read_reference,
        "coverage_version": read.coverage_version,
        "employee_number": read.employee_number,
        "plan_year": read.plan_year,
        "service_date": read.service_date,
        "plan_codes": list(read.plan_codes),
        "coverage_status": read.coverage_status,
        "coverage_effective_date": read.coverage_effective_date,
        "termination_date": read.termination_date,
        "health_fsa_election": read.health_fsa_election,
        "eligibility_standing": _standing(
            read.coverage_status,
            read.coverage_effective_date,
            read.termination_date,
            read.service_date,
            list(read.plan_codes),
        ),
        "read_at": read.read_at,
        "pinned_at": read.pinned_at,
        "superseded": read.superseded,
    }


def _receipt_payload(read: ReceiptRead, claim: ReimbursementClaim) -> dict:
    return {
        "receipt_read_reference": read.receipt_read_reference,
        "receipt_reference": read.receipt_reference,
        "outcome": read.outcome,
        "confirmed_provider": read.confirmed_provider,
        "confirmed_service_date": read.confirmed_service_date,
        "confirmed_billed_total": read.confirmed_billed_total,
        "file_checksum": read.file_checksum,
        "page_count": read.page_count,
        "rejection_reason_code": read.rejection_reason_code,
        "reviewed_at": read.reviewed_at,
        "pinned_at": read.pinned_at,
        "substantiated": _receipt_substantiates(read, claim),
        "superseded": read.superseded,
    }


def _card_payload(read: CardRead) -> dict:
    return {
        "card_read_reference": read.card_read_reference,
        "employee_number": read.employee_number,
        "provider_name": read.provider_name,
        "service_date": read.service_date,
        "transactions": [
            {
                "card_transaction_reference": line.card_transaction_reference,
                "posted_date": line.posted_date,
                "amount": line.amount,
                "status": line.status,
            }
            for line in read.transactions
        ],
        "posted_count": read.posted_count,
        "total_posted_amount": read.total_posted_amount,
        "read_at": read.read_at,
        "pinned_at": read.pinned_at,
        "superseded": read.superseded,
    }


def _package_payload(package: ReviewPackage) -> dict:
    return {
        "package_reference": package.package_reference,
        "package_version": package.package_version,
        "claim_reference": package.claim_reference,
        "claim_version": package.claim_version,
        "coverage_read_reference": package.coverage_read_reference,
        "coverage_version": package.coverage_version,
        "receipt_reference": package.receipt_reference,
        "card_read_reference": package.card_read_reference,
        "billed_amount": package.billed_amount,
        "card_total_posted": package.card_total_posted,
        "submitted_at": package.submitted_at,
        "submission_note": package.submission_note,
        "superseded": package.superseded,
    }


def _determination_payload(determination: DeterminationRead) -> dict:
    return {
        "determination_reference": determination.determination_reference,
        "determination_version": determination.determination_version,
        "claim_reference": determination.claim_reference,
        "package_version": determination.package_version,
        "outcome": determination.outcome,
        "approved_amount": determination.approved_amount,
        "employee_review_deadline": determination.employee_review_deadline,
        "issued_at": determination.issued_at,
        "read_at": determination.read_at,
        "superseded": determination.superseded,
    }


def _payment_payload(payment: PaymentRead) -> dict:
    return {
        "payment_reference": payment.payment_reference,
        "claim_reference": payment.claim_reference,
        "determination_version": payment.determination_version,
        "paid_amount": payment.paid_amount,
        "payment_date": payment.payment_date,
        "run_date": payment.run_date,
        "read_at": payment.read_at,
        "stale": payment.stale,
    }


def _request_payload(request: DocumentsRequest) -> dict:
    return {
        "request_reference": request.request_reference,
        "claim_reference": request.claim_reference,
        "reason_code": request.reason_code,
        "outstanding_documents": list(request.outstanding_documents),
        "documents_due_date": request.documents_due_date,
        "requested_at": request.requested_at,
        "note": request.note,
        "closed_at": request.closed_at,
        "closed_by": request.closed_by,
    }


def _event_payload(event: ClaimEvent) -> dict:
    return {
        "event_id": event.event_id,
        "event_type": event.event_type,
        "occurred_at": event.occurred_at,
        "local_date": event.local_date,
        "reason_code": event.reason_code,
        "changed_fields": list(event.changed_fields),
        "summary": event.summary,
    }


def _claim_versions(state: ClaimDeskState, claim_reference: str) -> List[ClaimVersion]:
    return sorted(
        (v for v in state.claim_versions.values() if v.claim_reference == claim_reference),
        key=lambda v: v.version_number,
    )


def _claim_requests(state: ClaimDeskState, claim: ReimbursementClaim) -> List[DocumentsRequest]:
    return sorted(
        (state.documents_requests[r] for r in claim.documents_request_references if r in state.documents_requests),
        key=lambda r: r.request_reference,
    )


def _open_request(state: ClaimDeskState, claim: ReimbursementClaim) -> Optional[DocumentsRequest]:
    for request in _claim_requests(state, claim):
        if request.closed_at is None:
            return request
    return None


def _payment_for(state: ClaimDeskState, claim: ReimbursementClaim) -> Optional[PaymentRead]:
    """Return the claim's own current payment mirror, never another claim's row."""
    if not claim.current_payment_reference:
        return None
    row = state.payment_reads.get(claim.current_payment_reference)
    if row is None or row.claim_reference != claim.claim_reference:
        return None
    return row


def _claim_payload(state: ClaimDeskState, claim: ReimbursementClaim) -> dict:
    coverage, receipt, card = _current_pins(state, claim)
    superseded_coverage = sorted(
        (r for r in state.coverage_reads.values() if r.claim_reference == claim.claim_reference and r.superseded),
        key=lambda r: (r.pinned_at, r.coverage_read_reference),
    )
    superseded_receipt = sorted(
        (r for r in state.receipt_reads.values() if r.claim_reference == claim.claim_reference and r.superseded),
        key=lambda r: (r.pinned_at, r.receipt_read_reference),
    )
    superseded_card = sorted(
        (r for r in state.card_reads.values() if r.claim_reference == claim.claim_reference and r.superseded),
        key=lambda r: (r.pinned_at, r.card_read_reference),
    )
    package = state.review_packages.get(claim.current_package_reference) if claim.current_package_reference else None
    determination = (
        state.determination_reads.get(claim.current_determination_reference)
        if claim.current_determination_reference
        else None
    )
    payment = _payment_for(state, claim)
    return {
        "claim_reference": claim.claim_reference,
        "state": claim.state,
        "current_version": claim.current_version,
        "plan_year": claim.plan_year,
        "employee_number": claim.employee_number,
        "employee_display_name": claim.employee_display_name,
        "plan_code": claim.plan_code,
        "service_date": claim.service_date,
        "provider_name": claim.provider_name,
        "billed_amount": claim.billed_amount,
        "service_type": claim.service_type,
        "prior_reimbursement_declared": claim.prior_reimbursement_declared,
        "filed_at": claim.filed_at,
        "filing_deadline": claim.filing_deadline,
        "current_local_date": _local_date_of(state.current_time).isoformat(),
        "package_stale": claim.package_stale,
        "versions": [_version_payload(v) for v in _claim_versions(state, claim.claim_reference)],
        "current_pins": {
            "coverage": _coverage_payload(coverage) if coverage else None,
            "receipt": _receipt_payload(receipt, claim) if receipt else None,
            "card": _card_payload(card) if card else None,
        },
        "superseded_pins": {
            "coverage": [_coverage_payload(r) for r in superseded_coverage],
            "receipt": [_receipt_payload(r, claim) for r in superseded_receipt],
            "card": [_card_payload(r) for r in superseded_card],
        },
        "current_package": _package_payload(package) if package else None,
        "current_determination": _determination_payload(determination) if determination else None,
        "current_payment": _payment_payload(payment) if payment else None,
        "determinations": [
            _determination_payload(d)
            for d in sorted(
                (d for d in state.determination_reads.values() if d.claim_reference == claim.claim_reference),
                key=lambda d: d.determination_version,
            )
        ],
        "payments": [
            _payment_payload(p)
            for p in sorted(
                (p for p in state.payment_reads.values() if p.claim_reference == claim.claim_reference),
                key=lambda p: (p.payment_date, p.payment_reference),
            )
        ],
        "documents_requests": [_request_payload(r) for r in _claim_requests(state, claim)],
    }


def _claim_row(state: ClaimDeskState, claim: ReimbursementClaim) -> dict:
    open_request = _open_request(state, claim)
    return {
        "claim_reference": claim.claim_reference,
        "state": claim.state,
        "current_version": claim.current_version,
        "employee_number": claim.employee_number,
        "employee_display_name": claim.employee_display_name,
        "plan_year": claim.plan_year,
        "service_date": claim.service_date,
        "provider_name": claim.provider_name,
        "billed_amount": claim.billed_amount,
        "filed_at": claim.filed_at,
        "filing_deadline": claim.filing_deadline,
        "documents_due_date": open_request.documents_due_date if open_request else None,
        "package_stale": claim.package_stale,
    }


def _coverage_current(read: Optional[CoverageRead], claim: ReimbursementClaim) -> bool:
    return (
        read is not None
        and not read.superseded
        and read.employee_number == claim.employee_number
        and read.service_date == claim.service_date
        and read.plan_year == claim.plan_year
    )


def _receipt_current(read: Optional[ReceiptRead], claim: ReimbursementClaim) -> bool:
    return (
        read is not None
        and not read.superseded
        and read.confirmed_provider == claim.provider_name
        and read.confirmed_service_date == claim.service_date
    )


def _card_current(read: Optional[CardRead], claim: ReimbursementClaim) -> bool:
    return (
        read is not None
        and not read.superseded
        and read.employee_number == claim.employee_number
        and read.provider_name == claim.provider_name
        and read.service_date == claim.service_date
    )


def _retire_downstream(state: ClaimDeskState, claim: ReimbursementClaim) -> List[str]:
    """Mark the submitted package stale, supersede the determination and flag the payment stale."""
    changed: List[str] = []
    if claim.current_package_reference:
        package = state.review_packages.get(claim.current_package_reference)
        if package is not None and not claim.package_stale:
            claim.package_stale = True
            changed.append("package_stale")
    if claim.current_determination_reference:
        determination = state.determination_reads.get(claim.current_determination_reference)
        if determination is not None and not determination.superseded:
            determination.superseded = True
            changed.append("current_determination_reference")
    if claim.current_payment_reference:
        payment = state.payment_reads.get(claim.current_payment_reference)
        if payment is not None and not payment.stale:
            payment.stale = True
            changed.append("current_payment_reference")
    return changed


def _close_open_request(state: ClaimDeskState, claim: ReimbursementClaim, now: str, closed_by: str) -> Optional[DocumentsRequest]:
    request = _open_request(state, claim)
    if request is None:
        return None
    request.closed_at = now
    request.closed_by = closed_by
    _add_event(
        state,
        claim.claim_reference,
        "DOCUMENTS-REQUEST-CLOSED",
        now,
        request.reason_code,
        ["documents_requests"],
        f"Documents request {request.request_reference} closed ({closed_by}).",
    )
    return request


def _claim_sequence(claim_reference: str) -> str:
    parts = claim_reference.split("-")
    return parts[-1] if parts else "0001"


# --- environment ----------------------------------------------------------


class ClaimDesk:
    """Harlow Foods benefits claim coordinator's intake and case desk."""

    def __init__(self, config: dict):
        merged = {
            "current_time": OPENING_TIME,
            "claims": deepcopy(OPENING_CLAIMS),
            "claim_versions": deepcopy(OPENING_VERSIONS),
            "claim_events": deepcopy(OPENING_EVENTS),
            "claim_seq": 1,
            "event_seq": 1,
        }
        merged.update(config or {})
        self.config = ClaimDeskState(**merged)

    # -- internal helpers ------------------------------------------------

    def _claim(self, claim_reference: str) -> ReimbursementClaim:
        return self.config.claims[claim_reference]

    def _local_today(self) -> date:
        return _local_date_of(self.config.current_time)

    def _now(self) -> str:
        return self.config.current_time

    def _current_version(self, claim: ReimbursementClaim) -> ClaimVersion:
        return self.config.claim_versions[f"{claim.claim_reference}#{claim.current_version}"]

    def _claim_not_found(self, claim_reference: str) -> dict:
        return _err("CLAIM-NOT-FOUND", f"No claim with reference {claim_reference}.", "claim_reference")

    def _open_duplicate(self, employee_number: int, service_date: str, exclude: Optional[str] = None) -> Optional[str]:
        for reference in sorted(self.config.claims):
            claim = self.config.claims[reference]
            if exclude is not None and reference == exclude:
                continue
            if claim.employee_number != employee_number:
                continue
            if claim.service_date != service_date:
                continue
            if claim.state in OPEN_STATES:
                return reference
        return None

    # -- tools -----------------------------------------------------------

    @tool
    def record_claim(
        self,
        employee_number: int,
        employee_display_name: str,
        plan_year: int,
        plan_code: PlanCode,
        service_date: str,
        provider_name: str,
        billed_amount: float,
        service_type: ServiceType,
        filed_at: Annotated[str, Field(json_schema_extra={"format": "date-time"})],
        prior_reimbursement_declared: bool,
    ) -> dict:
        """Intake an employee's health-FSA reimbursement filing as a new case of record.

        Validates the plan code, the service date against plan year 2026 and the current
        America/New_York date, the billed amount to the cent, the filed instant against the
        service date, the current date and the 90-day filing window, and refuses a second open
        claim for the same employee number and service date. Mints the claim reference and claim
        version 1 with state RECEIVED and no pins.

        Args:
            employee_number: Harlow Foods employee number of the claimant, e.g. 2481.
            employee_display_name: Claimant name as filed, e.g. "Elena Marsh".
            plan_year: Plan year claimed; 2026 is the only plan year on file.
            plan_code: Plan claimed from; FSA-HLTH only, FSA-DEP and MED-CHOICE are refused.
            service_date: America/New_York calendar date the service was incurred, YYYY-MM-DD.
            provider_name: Provider as filed, e.g. "Riverbend Urgent Care".
            billed_amount: Amount billed in USD to the cent, e.g. 486.00.
            service_type: URGENT-CARE, OFFICE-VISIT, LAB, RX, DENTAL or VISION.
            filed_at: Instant the employee filed, ISO-8601 with offset, e.g. 2026-07-14T10:00:00-04:00.
            prior_reimbursement_declared: The employee's own statement that the same service was
                already reimbursed elsewhere; carried to the reviewer, never adjudicated here.

        Returns:
            The full claim case with claim_reference, state, current_version, filing_deadline,
            current_local_date and empty pin/package/determination/payment references; or an error
            object carrying code and message when the filing is refused.
        """
        if isinstance(employee_number, bool) or not isinstance(employee_number, int):
            return _err("INVALID-EMPLOYEE-NUMBER", "employee_number must be an integer.", "employee_number")
        if not isinstance(employee_display_name, str) or not employee_display_name.strip():
            return _err("INVALID-NAME", "employee_display_name must be a non-blank name.", "employee_display_name")
        if isinstance(plan_year, bool) or not isinstance(plan_year, int):
            return _err("INVALID-PLAN-YEAR", "plan_year must be an integer plan year.", "plan_year")
        if plan_year != PLAN_YEAR:
            return _err(
                "PLAN-YEAR-UNSUPPORTED",
                f"plan_year {plan_year} is not on file; only plan year {PLAN_YEAR} is available.",
                "plan_year",
            )
        if plan_code != "FSA-HLTH":
            return _err(
                "PLAN-CODE-UNSUPPORTED",
                f"plan_code {plan_code!r} cannot be claimed at this desk; only FSA-HLTH health-FSA claims are accepted.",
                "plan_code",
            )
        try:
            service_day = _parse_calendar_date(service_date, "service_date")
        except ValueError as exc:
            return _err("INVALID-SERVICE-DATE", str(exc), "service_date")
        if service_day < PLAN_YEAR_START or service_day > PLAN_YEAR_END:
            return _err(
                "SERVICE-OUTSIDE-PLAN-YEAR",
                f"service_date {service_date} is outside plan year {PLAN_YEAR_START.isoformat()}..{PLAN_YEAR_END.isoformat()}.",
                "service_date",
            )
        today = self._local_today()
        if service_day > today:
            return _err(
                "FUTURE-SERVICE",
                f"service_date {service_date} is after the current America/New_York date {today.isoformat()}.",
                "service_date",
            )
        try:
            cents = _cents_of(billed_amount, "billed_amount")
        except ValueError as exc:
            return _err("INVALID-AMOUNT", str(exc), "billed_amount")
        if cents <= 0:
            return _err("INVALID-AMOUNT", "billed_amount must be positive.", "billed_amount")
        if not isinstance(provider_name, str) or not provider_name.strip():
            return _err("INVALID-PROVIDER", "provider_name must be a non-blank provider name.", "provider_name")
        if service_type not in SERVICE_TYPE_VALUES:
            return _err(
                "INVALID-SERVICE-TYPE",
                f"service_type must be one of {', '.join(SERVICE_TYPE_VALUES)}.",
                "service_type",
            )
        if not isinstance(prior_reimbursement_declared, bool):
            return _err(
                "INVALID-DECLARATION",
                "prior_reimbursement_declared must be a boolean.",
                "prior_reimbursement_declared",
            )
        try:
            filed = _parse_instant(filed_at, "filed_at")
        except ValueError as exc:
            return _err("INVALID-FILED-AT", str(exc), "filed_at")
        filed_local = filed.astimezone(ZONE).date()
        if filed_local < service_day:
            return _err(
                "FILED-BEFORE-SERVICE",
                f"filed_at {filed_at} is before service date {service_date}.",
                "filed_at",
            )
        if filed_local > today:
            return _err(
                "FILED-IN-FUTURE",
                f"filed_at {filed_at} is after the current America/New_York date {today.isoformat()}.",
                "filed_at",
            )
        deadline = _filing_deadline(service_date)
        if filed_local > _parse_calendar_date(deadline):
            return _err(
                "FILED-LATE",
                f"filed_at {filed_at} is later than the 90-day filing deadline {deadline} for service date {service_date}.",
                "filed_at",
            )
        duplicate = self._open_duplicate(employee_number, service_date)
        if duplicate is not None:
            return _err(
                "DUPLICATE-SERVICE",
                f"Employee {employee_number} already holds open claim {duplicate} for service date {service_date}.",
                "service_date",
            )

        state = self.config.model_copy(deep=True)
        reference = _next_reference(state, "claim_seq", f"CLM-{PLAN_YEAR}-", 4, state.claims)
        claim = ReimbursementClaim(
            claim_reference=reference,
            state="RECEIVED",
            current_version=1,
            employee_number=employee_number,
            employee_display_name=employee_display_name.strip(),
            plan_year=plan_year,
            plan_code=plan_code,
            service_date=service_date,
            provider_name=provider_name.strip(),
            billed_amount=_amount_from_cents(cents),
            service_type=service_type,
            prior_reimbursement_declared=prior_reimbursement_declared,
            filed_at=filed_at,
            filing_deadline=deadline,
        )
        state.claims[reference] = claim
        state.claim_versions[f"{reference}#1"] = ClaimVersion(
            claim_reference=reference,
            version_number=1,
            supersedes_version=None,
            employee_number=claim.employee_number,
            employee_display_name=claim.employee_display_name,
            plan_year=claim.plan_year,
            plan_code=claim.plan_code,
            service_date=claim.service_date,
            provider_name=claim.provider_name,
            billed_amount=claim.billed_amount,
            service_type=claim.service_type,
            prior_reimbursement_declared=claim.prior_reimbursement_declared,
            reason_code=None,
            recorded_at=filed_at,
        )
        _add_event(
            state,
            reference,
            "CLAIM-RECORDED",
            filed_at,
            None,
            ["claim_reference", "state"],
            f"Claim {reference} recorded at version 1, state RECEIVED.",
        )
        self.config = state
        return _claim_payload(self.config, self.config.claims[reference])

    @tool
    def get_claim(self, claim_reference: str) -> dict:
        """Read one complete case: header, every claim version, current and superseded pins,
        package, mirrored determination and payment, and documents requests.

        Pure read; no state change. The employee's state label, documents-due date and outcome
        are taken from this surface.

        Args:
            claim_reference: Claim identifier, e.g. CLM-2026-0001, from record_claim or list_claims.

        Returns:
            The claim header with filing_deadline, current_local_date and package_stale, plus
            versions, current_pins, superseded_pins, current_package, current_determination,
            current_payment and documents_requests; or an error object when the reference is unknown.
        """
        if not isinstance(claim_reference, str) or claim_reference not in self.config.claims:
            return self._claim_not_found(claim_reference)
        return _claim_payload(self.config, self._claim(claim_reference))

    @tool
    def list_claims(
        self,
        state: Optional[ClaimState] = None,
        employee_number: Optional[int] = None,
        service_date_from: Optional[str] = None,
        service_date_to: Optional[str] = None,
        provider_name: Optional[str] = None,
        claim_reference: Optional[str] = None,
        limit: int = 25,
        offset: int = 0,
    ) -> dict:
        """Find the case to work on by state, employee number, service-date window, provider or reference.

        Pure read over all claims, newest filed first; filters combine with AND.

        Args:
            state: Filter by claim state: RECEIVED, AWAITING-DOCS, IN-REVIEW, DETERMINED, PAID or RETURNED.
            employee_number: Filter to one employee's claims, e.g. 2481.
            service_date_from: Inclusive lower bound on service_date, YYYY-MM-DD.
            service_date_to: Inclusive upper bound on service_date, YYYY-MM-DD.
            provider_name: Exact provider name filter, e.g. "Riverbend Urgent Care".
            claim_reference: Filter to one claim reference, e.g. CLM-2026-0001.
            limit: Page size, 1-100. Defaults to 25.
            offset: Number of matching claims to skip. Defaults to 0.

        Returns:
            items (each carrying the claim header, documents_due_date and package_stale), total
            before pagination, limit and offset; or an error object for an invalid filter.
        """
        if state is not None and state not in CLAIM_STATES:
            return _err(
                "INVALID-FILTER",
                f"state must be one of {', '.join(CLAIM_STATES)}.",
                "state",
            )
        bounds = {}
        for name, value in (("service_date_from", service_date_from), ("service_date_to", service_date_to)):
            if value is None:
                continue
            try:
                bounds[name] = _parse_calendar_date(value, name)
            except ValueError as exc:
                return _err("INVALID-FILTER", str(exc), name)
        if isinstance(limit, bool) or not isinstance(limit, int) or limit < 1 or limit > 100:
            return _err("INVALID-FILTER", "limit must be an integer from 1 to 100.", "limit")
        if isinstance(offset, bool) or not isinstance(offset, int) or offset < 0:
            return _err("INVALID-FILTER", "offset must be a non-negative integer.", "offset")

        rows = []
        for claim in self.config.claims.values():
            if state is not None and claim.state != state:
                continue
            if employee_number is not None and claim.employee_number != employee_number:
                continue
            if provider_name is not None and claim.provider_name != provider_name:
                continue
            if claim_reference is not None and claim.claim_reference != claim_reference:
                continue
            day = _parse_calendar_date(claim.service_date)
            if "service_date_from" in bounds and day < bounds["service_date_from"]:
                continue
            if "service_date_to" in bounds and day > bounds["service_date_to"]:
                continue
            rows.append(claim)
        rows.sort(key=lambda c: (_parse_instant(c.filed_at), c.claim_reference), reverse=True)
        total = len(rows)
        page = rows[offset : offset + limit]
        return {
            "items": [_claim_row(self.config, claim) for claim in page],
            "total": total,
            "limit": limit,
            "offset": offset,
        }

    @tool
    def correct_claim(
        self,
        claim_reference: str,
        reason_code: CorrectionReason,
        employee_number: Optional[int] = None,
        employee_display_name: Optional[str] = None,
        service_date: Optional[str] = None,
        provider_name: Optional[str] = None,
        billed_amount: Optional[float] = None,
        service_type: Optional[ServiceType] = None,
        prior_reimbursement_declared: Optional[bool] = None,
    ) -> dict:
        """Repair a mistaken header fact by minting a new claim version instead of editing history.

        Retires the pins the wrong fact supported: an employee-number or service-date change
        retires the coverage, receipt and card pins; a provider change retires the receipt and
        card pins; a billed-amount change retires the receipt pin. The claim returns to RECEIVED
        (or stays AWAITING-DOCS with its open documents request), the submitted package becomes
        stale, the determination is superseded and a posted payment stays readable but stale.

        Args:
            claim_reference: Claim to correct, e.g. CLM-2026-0001.
            reason_code: WRONG-EMPLOYEE-NUMBER, WRONG-SERVICE-DATE, WRONG-PROVIDER,
                WRONG-BILLED-AMOUNT, WRONG-SERVICE-TYPE or PRIOR-REIMBURSEMENT-CORRECTION.
            employee_number: Corrected employee number; omit to keep the current value.
            employee_display_name: Corrected claimant name; omit to keep the current value.
            service_date: Corrected service date YYYY-MM-DD; omit to keep the current value.
            provider_name: Corrected provider name; omit to keep the current value.
            billed_amount: Corrected billed USD amount to the cent; omit to keep the current value.
            service_type: Corrected expense type; omit to keep the current value.
            prior_reimbursement_declared: Corrected declaration; omit to keep the current value.

        Returns:
            claim_reference, state, current_version, billed_amount, invalidated_pins, package
            pointers, the new version object and documents_requests; or an error object.
        """
        if not isinstance(claim_reference, str) or claim_reference not in self.config.claims:
            return self._claim_not_found(claim_reference)
        claim = self._claim(claim_reference)
        if claim.state == "RETURNED":
            return _err(
                "CLAIM-CLOSED",
                f"Claim {claim_reference} is RETURNED and cannot be reopened; file a new claim instead.",
                "claim_reference",
            )
        if reason_code not in CORRECTION_REASON_VALUES:
            return _err(
                "INVALID-REASON",
                f"reason_code must be one of {', '.join(CORRECTION_REASON_VALUES)}.",
                "reason_code",
            )
        current = self._current_version(claim)
        proposed = {
            "employee_number": claim.employee_number,
            "employee_display_name": claim.employee_display_name,
            "service_date": claim.service_date,
            "provider_name": claim.provider_name,
            "billed_amount": claim.billed_amount,
            "service_type": claim.service_type,
            "prior_reimbursement_declared": claim.prior_reimbursement_declared,
        }
        supplied = []
        if employee_number is not None:
            if isinstance(employee_number, bool) or not isinstance(employee_number, int):
                return _err("INVALID-EMPLOYEE-NUMBER", "employee_number must be an integer.", "employee_number")
            proposed["employee_number"] = employee_number
            supplied.append("employee_number")
        if employee_display_name is not None:
            if not isinstance(employee_display_name, str) or not employee_display_name.strip():
                return _err("INVALID-NAME", "employee_display_name must be a non-blank name.", "employee_display_name")
            proposed["employee_display_name"] = employee_display_name.strip()
            supplied.append("employee_display_name")
        if service_date is not None:
            try:
                day = _parse_calendar_date(service_date, "service_date")
            except ValueError as exc:
                return _err("INVALID-SERVICE-DATE", str(exc), "service_date")
            if day < PLAN_YEAR_START or day > PLAN_YEAR_END:
                return _err(
                    "SERVICE-OUTSIDE-PLAN-YEAR",
                    f"service_date {service_date} is outside plan year {PLAN_YEAR_START.isoformat()}..{PLAN_YEAR_END.isoformat()}.",
                    "service_date",
                )
            if day > self._local_today():
                return _err(
                    "FUTURE-SERVICE",
                    f"service_date {service_date} is after the current America/New_York date {self._local_today().isoformat()}.",
                    "service_date",
                )
            proposed["service_date"] = service_date
            supplied.append("service_date")
        if provider_name is not None:
            if not isinstance(provider_name, str) or not provider_name.strip():
                return _err("INVALID-PROVIDER", "provider_name must be a non-blank provider name.", "provider_name")
            proposed["provider_name"] = provider_name.strip()
            supplied.append("provider_name")
        if billed_amount is not None:
            try:
                cents = _cents_of(billed_amount, "billed_amount")
            except ValueError as exc:
                return _err("INVALID-AMOUNT", str(exc), "billed_amount")
            if cents <= 0:
                return _err("INVALID-AMOUNT", "billed_amount must be positive.", "billed_amount")
            proposed["billed_amount"] = _amount_from_cents(cents)
            supplied.append("billed_amount")
        if service_type is not None:
            if service_type not in SERVICE_TYPE_VALUES:
                return _err(
                    "INVALID-SERVICE-TYPE",
                    f"service_type must be one of {', '.join(SERVICE_TYPE_VALUES)}.",
                    "service_type",
                )
            proposed["service_type"] = service_type
            supplied.append("service_type")
        if prior_reimbursement_declared is not None:
            if not isinstance(prior_reimbursement_declared, bool):
                return _err(
                    "INVALID-DECLARATION",
                    "prior_reimbursement_declared must be a boolean.",
                    "prior_reimbursement_declared",
                )
            proposed["prior_reimbursement_declared"] = prior_reimbursement_declared
            supplied.append("prior_reimbursement_declared")
        if not supplied:
            return _err("NO-CHANGES", "Supply at least one header field to correct.", "claim_reference")
        changed = [name for name in supplied if proposed[name] != getattr(claim, name)]
        if not changed:
            return _err("NO-CHANGES", "Every supplied value equals the current claim version; nothing to correct.", "claim_reference")
        if "employee_number" in changed or "service_date" in changed:
            duplicate = self._open_duplicate(
                proposed["employee_number"], proposed["service_date"], exclude=claim_reference
            )
            if duplicate is not None:
                return _err(
                    "DUPLICATE-SERVICE",
                    f"Employee {proposed['employee_number']} already holds open claim {duplicate} for service date {proposed['service_date']}.",
                    "service_date",
                )

        keys_changed = set(changed)
        retire_coverage = bool(keys_changed & {"employee_number", "service_date"})
        retire_receipt = bool(keys_changed & {"employee_number", "service_date", "provider_name", "billed_amount"})
        retire_card = bool(keys_changed & {"employee_number", "service_date", "provider_name"})

        now = self._now()
        state = self.config.model_copy(deep=True)
        work = state.claims[claim_reference]
        old_version = state.claim_versions[f"{claim_reference}#{work.current_version}"]
        old_version.superseded = True
        new_number = work.current_version + 1
        state.claim_versions[f"{claim_reference}#{new_number}"] = ClaimVersion(
            claim_reference=claim_reference,
            version_number=new_number,
            supersedes_version=work.current_version,
            employee_number=proposed["employee_number"],
            employee_display_name=proposed["employee_display_name"],
            plan_year=work.plan_year,
            plan_code=work.plan_code,
            service_date=proposed["service_date"],
            provider_name=proposed["provider_name"],
            billed_amount=proposed["billed_amount"],
            service_type=proposed["service_type"],
            prior_reimbursement_declared=proposed["prior_reimbursement_declared"],
            reason_code=reason_code,
            recorded_at=now,
        )
        work.current_version = new_number
        work.employee_number = proposed["employee_number"]
        work.employee_display_name = proposed["employee_display_name"]
        work.service_date = proposed["service_date"]
        work.provider_name = proposed["provider_name"]
        work.billed_amount = proposed["billed_amount"]
        work.service_type = proposed["service_type"]
        work.prior_reimbursement_declared = proposed["prior_reimbursement_declared"]
        work.filing_deadline = _filing_deadline(work.service_date)

        if retire_coverage and work.current_coverage_read_reference:
            read = state.coverage_reads.get(work.current_coverage_read_reference)
            if read is not None:
                read.superseded = True
            work.current_coverage_read_reference = None
            _add_event(state, claim_reference, "PIN-SUPERSEDED", now, reason_code, ["current_coverage_read_reference"], "Coverage pin retired by header correction.")
        if retire_receipt and work.current_receipt_read_reference:
            read = state.receipt_reads.get(work.current_receipt_read_reference)
            if read is not None:
                read.superseded = True
            work.current_receipt_read_reference = None
            _add_event(state, claim_reference, "PIN-SUPERSEDED", now, reason_code, ["current_receipt_read_reference"], "Receipt pin retired by header correction.")
        if retire_card and work.current_card_read_reference:
            read = state.card_reads.get(work.current_card_read_reference)
            if read is not None:
                read.superseded = True
            work.current_card_read_reference = None
            _add_event(state, claim_reference, "PIN-SUPERSEDED", now, reason_code, ["current_card_read_reference"], "Card pin retired by header correction.")

        changed_fields = list(changed) + ["current_version", "state"]
        changed_fields += _retire_downstream(state, work)
        open_request = _open_request(state, work)
        work.state = "AWAITING-DOCS" if open_request is not None else "RECEIVED"
        _add_event(
            state,
            claim_reference,
            "CLAIM-CORRECTED",
            now,
            reason_code,
            changed_fields,
            f"Claim {claim_reference} corrected to version {new_number} ({reason_code}).",
        )
        self.config = state
        work = self.config.claims[claim_reference]
        determination = (
            self.config.determination_reads.get(work.current_determination_reference)
            if work.current_determination_reference
            else None
        )
        return {
            "claim_reference": claim_reference,
            "state": work.state,
            "current_version": work.current_version,
            "billed_amount": work.billed_amount,
            "invalidated_pins": {
                "coverage": retire_coverage,
                "receipt": retire_receipt,
                "card": retire_card,
            },
            "current_package_reference": work.current_package_reference,
            "package_stale": work.package_stale,
            "new_version": _version_payload(self.config.claim_versions[f"{claim_reference}#{work.current_version}"]),
            "current_determination": _determination_payload(determination) if determination else None,
            "documents_requests": [_request_payload(r) for r in _claim_requests(self.config, work)],
        }

    @tool
    def pin_coverage_read(
        self,
        claim_reference: str,
        coverage_version: str,
        employee_number: int,
        plan_year: int,
        service_date: str,
        plan_codes: List[PlanCode],
        coverage_status: CoverageStatus,
        coverage_effective_date: str,
        health_fsa_election: float,
        read_at: Annotated[str, Field(json_schema_extra={"format": "date-time"})],
        termination_date: Optional[str] = None,
    ) -> dict:
        """Pin the enrollment coordinator's CoverageBook standing for the claimant and service date.

        The standing is derived here, not decided: ACTIVE only when the coverage status is ACTIVE,
        the effective date is on or before the service date, no termination date is on or before
        it and FSA-HLTH is among the plan codes. A NOT-ACTIVE standing is still stored; submission
        then refuses. A re-pin supersedes the earlier pin instead of editing it.

        Args:
            claim_reference: Claim being worked, e.g. CLM-2026-0001.
            coverage_version: CoverageBook's enrollment version identifier being mirrored.
            employee_number: Employee the standing answers for; must equal the current claim version.
            plan_year: Plan year of the enrollment version, e.g. 2026.
            service_date: The single service date this read answers, YYYY-MM-DD.
            plan_codes: Plan codes on the enrollment, e.g. ["MED-CHOICE","FSA-HLTH"].
            coverage_status: ACTIVE, PENDING or TERMINATED.
            coverage_effective_date: Coverage effective date YYYY-MM-DD, e.g. 2026-01-01.
            health_fsa_election: Health-FSA election in USD to the cent, e.g. 2750.00; a fact only.
            read_at: Instant CoverageBook answered, ISO-8601 with offset; not before the claim was
                filed and not after the current instant.
            termination_date: Coverage termination date YYYY-MM-DD, or null when none is on file.

        Returns:
            claim_reference, state, package_stale and the pinned coverage_read object; or an error
            object when the subject is stale or the read instant is impossible.
        """
        if not isinstance(claim_reference, str) or claim_reference not in self.config.claims:
            return self._claim_not_found(claim_reference)
        claim = self._claim(claim_reference)
        if claim.state == "RETURNED":
            return _err(
                "CLAIM-CLOSED",
                f"Claim {claim_reference} is RETURNED and accepts no further pins.",
                "claim_reference",
            )
        if not isinstance(coverage_version, str) or not coverage_version.strip():
            return _err("INVALID-COVERAGE-VERSION", "coverage_version must be a non-blank version identifier.", "coverage_version")
        if isinstance(employee_number, bool) or not isinstance(employee_number, int):
            return _err("INVALID-EMPLOYEE-NUMBER", "employee_number must be an integer.", "employee_number")
        if employee_number != claim.employee_number:
            return _err(
                "STALE-SUBJECT",
                f"employee_number {employee_number} does not match the current claim version's employee number {claim.employee_number}.",
                "employee_number",
            )
        if isinstance(plan_year, bool) or not isinstance(plan_year, int) or plan_year != claim.plan_year:
            return _err(
                "STALE-SUBJECT",
                f"plan_year {plan_year!r} does not match the claim's plan year {claim.plan_year}.",
                "plan_year",
            )
        try:
            _parse_calendar_date(service_date, "service_date")
        except ValueError as exc:
            return _err("INVALID-SERVICE-DATE", str(exc), "service_date")
        if service_date != claim.service_date:
            return _err(
                "STALE-SUBJECT",
                f"service_date {service_date} does not match the current claim version's service date {claim.service_date}.",
                "service_date",
            )
        if not isinstance(plan_codes, list) or not plan_codes:
            return _err("INVALID-PLAN-CODES", "plan_codes must be a non-empty list of plan codes.", "plan_codes")
        for code in plan_codes:
            if code not in PLAN_CODE_VALUES:
                return _err(
                    "INVALID-PLAN-CODES",
                    f"plan code {code!r} is not one of {', '.join(PLAN_CODE_VALUES)}.",
                    "plan_codes",
                )
        if coverage_status not in COVERAGE_STATUS_VALUES:
            return _err(
                "INVALID-COVERAGE-STATUS",
                f"coverage_status must be one of {', '.join(COVERAGE_STATUS_VALUES)}.",
                "coverage_status",
            )
        try:
            _parse_calendar_date(coverage_effective_date, "coverage_effective_date")
        except ValueError as exc:
            return _err("INVALID-DATE", str(exc), "coverage_effective_date")
        if termination_date is not None:
            try:
                _parse_calendar_date(termination_date, "termination_date")
            except ValueError as exc:
                return _err("INVALID-DATE", str(exc), "termination_date")
        try:
            election_cents = _cents_of(health_fsa_election, "health_fsa_election")
        except ValueError as exc:
            return _err("INVALID-ELECTION", str(exc), "health_fsa_election")
        if election_cents < 0:
            return _err("INVALID-ELECTION", "health_fsa_election must not be negative.", "health_fsa_election")
        try:
            read_instant = _parse_instant(read_at, "read_at")
        except ValueError as exc:
            return _err("INVALID-READ-AT", str(exc), "read_at")
        if read_instant < _parse_instant(claim.filed_at):
            return _err(
                "READ-BEFORE-FILING",
                f"read_at {read_at} precedes the claim's filed_at {claim.filed_at}.",
                "read_at",
            )
        if read_instant > _parse_instant(self.config.current_time):
            return _err(
                "READ-IN-FUTURE",
                f"read_at {read_at} is after the current instant {self.config.current_time}.",
                "read_at",
            )

        now = self._now()
        state = self.config.model_copy(deep=True)
        work = state.claims[claim_reference]
        if work.current_coverage_read_reference:
            previous = state.coverage_reads.get(work.current_coverage_read_reference)
            if previous is not None:
                previous.superseded = True
                _add_event(state, claim_reference, "PIN-SUPERSEDED", now, None, ["current_coverage_read_reference"], f"Coverage pin {previous.coverage_read_reference} superseded.")
        reference = _next_reference(state, "coverage_seq", f"COV-{PLAN_YEAR}-", 4, state.coverage_reads)
        state.coverage_reads[reference] = CoverageRead(
            coverage_read_reference=reference,
            coverage_version=coverage_version,
            claim_reference=claim_reference,
            claim_version=work.current_version,
            employee_number=employee_number,
            plan_year=plan_year,
            service_date=service_date,
            plan_codes=list(plan_codes),
            coverage_status=coverage_status,
            coverage_effective_date=coverage_effective_date,
            termination_date=termination_date,
            health_fsa_election=_amount_from_cents(election_cents),
            eligibility_standing=_standing(coverage_status, coverage_effective_date, termination_date, service_date, list(plan_codes)),
            read_at=read_at,
            pinned_at=now,
        )
        work.current_coverage_read_reference = reference
        changed = ["current_coverage_read_reference"]
        if work.state in ("DETERMINED", "PAID"):
            changed += _retire_downstream(state, work)
            work.state = "RECEIVED"
            changed.append("state")
        elif work.current_package_reference and not work.package_stale:
            work.package_stale = True
            changed.append("package_stale")
        _add_event(state, claim_reference, "COVERAGE-READ-PINNED", now, None, changed, f"Coverage read {reference} pinned from version {coverage_version} ({coverage_status}).")
        self.config = state
        work = self.config.claims[claim_reference]
        return {
            "claim_reference": claim_reference,
            "state": work.state,
            "package_stale": work.package_stale,
            "coverage_read": _coverage_payload(self.config.coverage_reads[reference]),
        }

    @tool
    def pin_receipt_read(
        self,
        claim_reference: str,
        receipt_reference: str,
        outcome: DocumentOutcome,
        confirmed_provider: str,
        confirmed_service_date: str,
        confirmed_billed_total: float,
        file_checksum: str,
        page_count: int,
        reviewed_at: Annotated[str, Field(json_schema_extra={"format": "date-time"})],
        rejection_reason_code: Optional[RejectionReason] = None,
        outstanding_documents: Optional[List[str]] = None,
        documents_due_date: Optional[str] = None,
    ) -> dict:
        """Pin the document clerk's ReceiptVault review, the only evidence that substantiates the billed amount.

        A REJECTED review opens a documents request (default due date 14 days after the current
        America/New_York date, 2026-08-03 at the opening instant) and moves the claim to
        AWAITING-DOCS; the chase date is not fatal while the 90-day filing deadline stands. Any
        re-pin retires the standing decision first: the current determination is superseded, a
        posted payment stays readable but stale and the submitted package becomes stale, so the
        case must be re-evidenced and resubmitted before it can be decided again. An ACCEPTED
        review leaves the state unchanged (except for that retirement) but makes any submitted
        package stale. A DETERMINED or PAID claim returns to RECEIVED on an accepted read. A
        re-pin supersedes the earlier receipt read.

        Args:
            claim_reference: Claim being worked, e.g. CLM-2026-0001.
            receipt_reference: ReceiptVault's receipt reference, e.g. RCV-2026-0001; may be pinned
                to exactly one claim.
            outcome: ACCEPTED or REJECTED as decided by the document clerk.
            confirmed_provider: Provider the document confirms, e.g. "Riverbend Urgent Care".
            confirmed_service_date: Service date the document confirms, YYYY-MM-DD.
            confirmed_billed_total: Billed total the document confirms in USD to the cent, e.g. 486.00.
            file_checksum: Checksum of the reviewed file as recorded by the clerk.
            page_count: Number of pages the clerk reviewed, e.g. 2.
            reviewed_at: Instant ReceiptVault reviewed the document, ISO-8601 with offset.
            rejection_reason_code: Required when outcome is REJECTED; omit when ACCEPTED.
            outstanding_documents: Documents the employee must supply when REJECTED.
            documents_due_date: Chase date YYYY-MM-DD; defaults to 14 days after the current date.

        Returns:
            claim_reference, state, package_stale, the receipt_read pin and any documents_request
            raised; or an error object when the receipt is in use or the read is impossible.
        """
        if not isinstance(claim_reference, str) or claim_reference not in self.config.claims:
            return self._claim_not_found(claim_reference)
        claim = self._claim(claim_reference)
        if claim.state == "RETURNED":
            return _err(
                "CLAIM-CLOSED",
                f"Claim {claim_reference} is RETURNED and accepts no further pins.",
                "claim_reference",
            )
        if not isinstance(receipt_reference, str) or not receipt_reference.strip():
            return _err("INVALID-RECEIPT-REFERENCE", "receipt_reference must be a non-blank reference.", "receipt_reference")
        for read in self.config.receipt_reads.values():
            if read.receipt_reference == receipt_reference and read.claim_reference != claim_reference:
                return _err(
                    "RECEIPT-IN-USE",
                    f"Receipt {receipt_reference} is already pinned to claim {read.claim_reference}.",
                    "receipt_reference",
                )
        if outcome not in DOCUMENT_OUTCOME_VALUES:
            return _err(
                "INVALID-OUTCOME",
                f"outcome must be one of {', '.join(DOCUMENT_OUTCOME_VALUES)}.",
                "outcome",
            )
        if outcome == "REJECTED":
            if rejection_reason_code is None:
                return _err(
                    "REJECTION-REASON-REQUIRED",
                    "rejection_reason_code is required when outcome is REJECTED.",
                    "rejection_reason_code",
                )
            if rejection_reason_code not in REJECTION_REASON_VALUES:
                return _err(
                    "INVALID-REJECTION-REASON",
                    f"rejection_reason_code must be one of {', '.join(REJECTION_REASON_VALUES)}.",
                    "rejection_reason_code",
                )
        elif rejection_reason_code is not None:
            return _err(
                "INVALID-REJECTION-REASON",
                "rejection_reason_code must be omitted when outcome is ACCEPTED.",
                "rejection_reason_code",
            )
        if not isinstance(confirmed_provider, str) or not confirmed_provider.strip():
            return _err("INVALID-PROVIDER", "confirmed_provider must be a non-blank provider name.", "confirmed_provider")
        try:
            _parse_calendar_date(confirmed_service_date, "confirmed_service_date")
        except ValueError as exc:
            return _err("INVALID-SERVICE-DATE", str(exc), "confirmed_service_date")
        try:
            total_cents = _cents_of(confirmed_billed_total, "confirmed_billed_total")
        except ValueError as exc:
            return _err("INVALID-AMOUNT", str(exc), "confirmed_billed_total")
        if total_cents <= 0:
            return _err("INVALID-AMOUNT", "confirmed_billed_total must be positive.", "confirmed_billed_total")
        if not isinstance(file_checksum, str) or not file_checksum.strip():
            return _err("INVALID-CHECKSUM", "file_checksum must be a non-blank checksum value.", "file_checksum")
        if isinstance(page_count, bool) or not isinstance(page_count, int) or page_count < 1:
            return _err("INVALID-PAGE-COUNT", "page_count must be an integer of at least 1.", "page_count")
        try:
            reviewed = _parse_instant(reviewed_at, "reviewed_at")
        except ValueError as exc:
            return _err("INVALID-REVIEWED-AT", str(exc), "reviewed_at")
        if reviewed < _parse_instant(claim.filed_at):
            return _err(
                "READ-BEFORE-FILING",
                f"reviewed_at {reviewed_at} precedes the claim's filed_at {claim.filed_at}.",
                "reviewed_at",
            )
        if reviewed > _parse_instant(self.config.current_time):
            return _err(
                "READ-IN-FUTURE",
                f"reviewed_at {reviewed_at} is after the current instant {self.config.current_time}.",
                "reviewed_at",
            )
        today = self._local_today()
        due_date = documents_due_date
        if due_date is not None:
            try:
                due = _parse_calendar_date(due_date, "documents_due_date")
            except ValueError as exc:
                return _err("INVALID-DUE-DATE", str(exc), "documents_due_date")
            if due < today:
                return _err(
                    "INVALID-DUE-DATE",
                    f"documents_due_date {due_date} precedes the current America/New_York date {today.isoformat()}.",
                    "documents_due_date",
                )
        documents = None
        if outstanding_documents is not None:
            if not isinstance(outstanding_documents, list) or not all(
                isinstance(item, str) and item.strip() for item in outstanding_documents
            ):
                return _err(
                    "INVALID-DOCUMENTS",
                    "outstanding_documents must be a list of non-blank document descriptions.",
                    "outstanding_documents",
                )
            documents = [item for item in outstanding_documents]

        now = self._now()
        state = self.config.model_copy(deep=True)
        work = state.claims[claim_reference]
        if work.current_receipt_read_reference:
            previous = state.receipt_reads.get(work.current_receipt_read_reference)
            if previous is not None:
                previous.superseded = True
                _add_event(state, claim_reference, "PIN-SUPERSEDED", now, None, ["current_receipt_read_reference"], f"Receipt pin {previous.receipt_read_reference} superseded.")
        reference = _next_reference(state, "receipt_seq", f"RCTR-{PLAN_YEAR}-", 4, state.receipt_reads)
        state.receipt_reads[reference] = ReceiptRead(
            receipt_read_reference=reference,
            receipt_reference=receipt_reference,
            claim_reference=claim_reference,
            claim_version=work.current_version,
            outcome=outcome,
            confirmed_provider=confirmed_provider.strip(),
            confirmed_service_date=confirmed_service_date,
            confirmed_billed_total=_amount_from_cents(total_cents),
            file_checksum=file_checksum,
            page_count=page_count,
            rejection_reason_code=rejection_reason_code,
            reviewed_at=reviewed_at,
            pinned_at=now,
        )
        work.current_receipt_read_reference = reference
        changed = ["current_receipt_read_reference"]
        request_reference = None
        if outcome == "REJECTED":
            documents = documents or [
                f"Corrected itemized statement (rejection reason {rejection_reason_code})"
            ]
            due_date = due_date or _default_due_date(today)
            changed += _retire_downstream(state, work)
            _close_open_request(state, work, now, "CLOSED")
            request_reference = _next_reference(state, "request_seq", f"DRQ-{PLAN_YEAR}-", 4, state.documents_requests)
            state.documents_requests[request_reference] = DocumentsRequest(
                request_reference=request_reference,
                claim_reference=claim_reference,
                reason_code="DOCUMENT-REJECTED",
                outstanding_documents=documents,
                documents_due_date=due_date,
                requested_at=now,
                note=f"Receipt {receipt_reference} rejected ({rejection_reason_code}).",
            )
            work.documents_request_references.append(request_reference)
            work.state = "AWAITING-DOCS"
            changed += ["state", "documents_requests"]
            _add_event(state, claim_reference, "DOCUMENTS-REQUESTED", now, rejection_reason_code, ["documents_requests", "state"], f"Documents request {request_reference} opened (due {due_date}).")
        else:
            if work.state in ("DETERMINED", "PAID"):
                changed += _retire_downstream(state, work)
                work.state = "RECEIVED"
                changed.append("state")
            elif work.current_package_reference and not work.package_stale:
                work.package_stale = True
                changed.append("package_stale")
        _add_event(state, claim_reference, "RECEIPT-READ-PINNED", now, rejection_reason_code, changed, f"Receipt read {reference} pinned ({outcome}) from receipt {receipt_reference}.")
        self.config = state
        work = self.config.claims[claim_reference]
        request = self.config.documents_requests.get(request_reference) if request_reference else None
        return {
            "claim_reference": claim_reference,
            "state": work.state,
            "package_stale": work.package_stale,
            "receipt_read": _receipt_payload(self.config.receipt_reads[reference], work),
            "documents_request": _request_payload(request) if request else None,
        }

    @tool
    def pin_card_read(
        self,
        claim_reference: str,
        employee_number: int,
        provider_name: str,
        service_date: str,
        transactions: List[Dict[str, Union[str, float]]],
        read_at: Annotated[str, Field(json_schema_extra={"format": "date-time"})],
    ) -> dict:
        """Pin CardLedger's posted-transaction picture for the claimant, provider and service date.

        The total posted amount is the sum of POSTED lines only; VOIDED and CORRECTED lines are
        excluded. The card read is evidence of what the card already paid and never substantiates
        the charge. An empty transactions list means no charge posted that day. A corrected or
        voided charge arrives as a new read that supersedes this one; a DETERMINED or PAID claim
        returns to RECEIVED with its determination superseded and its payment readable but stale.

        Args:
            claim_reference: Claim being worked, e.g. CLM-2026-0001.
            employee_number: Cardholder employee number; must equal the current claim version.
            provider_name: Merchant the read covers; must equal the current claim version.
            service_date: Service date the read covers, YYYY-MM-DD; must equal the claim version.
            transactions: Lines served by CardLedger, each with card_transaction_reference (string),
                posted_date (YYYY-MM-DD), amount (USD number) and status (POSTED, VOIDED or CORRECTED).
            read_at: Instant CardLedger answered, ISO-8601 with offset; not before the latest posted
                date and not after the current instant.

        Returns:
            claim_reference, state, package_stale and the pinned card_read object with posted_count
            and total_posted_amount; or an error object when the subject or a line is invalid.
        """
        if not isinstance(claim_reference, str) or claim_reference not in self.config.claims:
            return self._claim_not_found(claim_reference)
        claim = self._claim(claim_reference)
        if claim.state == "RETURNED":
            return _err(
                "CLAIM-CLOSED",
                f"Claim {claim_reference} is RETURNED and accepts no further pins.",
                "claim_reference",
            )
        if isinstance(employee_number, bool) or not isinstance(employee_number, int):
            return _err("INVALID-EMPLOYEE-NUMBER", "employee_number must be an integer.", "employee_number")
        if employee_number != claim.employee_number:
            return _err(
                "STALE-SUBJECT",
                f"employee_number {employee_number} does not match the current claim version's employee number {claim.employee_number}.",
                "employee_number",
            )
        if not isinstance(provider_name, str) or provider_name.strip() != claim.provider_name:
            return _err(
                "STALE-SUBJECT",
                f"provider_name {provider_name!r} does not match the current claim version's provider {claim.provider_name!r}.",
                "provider_name",
            )
        try:
            _parse_calendar_date(service_date, "service_date")
        except ValueError as exc:
            return _err("INVALID-SERVICE-DATE", str(exc), "service_date")
        if service_date != claim.service_date:
            return _err(
                "STALE-SUBJECT",
                f"service_date {service_date} does not match the current claim version's service date {claim.service_date}.",
                "service_date",
            )
        if not isinstance(transactions, list):
            return _err("INVALID-TRANSACTION", "transactions must be a list of transaction lines.", "transactions")
        lines: List[CardTransaction] = []
        for line in transactions:
            if not isinstance(line, dict):
                return _err("INVALID-TRANSACTION", "each transaction line must be an object.", "transactions")
            extra = set(line) - {"card_transaction_reference", "posted_date", "amount", "status"}
            if extra:
                return _err(
                    "INVALID-TRANSACTION",
                    f"transaction line carries unknown keys {sorted(extra)}; expected card_transaction_reference, posted_date, amount, status.",
                    "transactions",
                )
            reference = line.get("card_transaction_reference")
            if not isinstance(reference, str) or not reference.strip():
                return _err("INVALID-TRANSACTION", "card_transaction_reference must be a non-blank reference.", "transactions")
            posted_date = line.get("posted_date")
            try:
                _parse_calendar_date(posted_date, "posted_date")
            except ValueError as exc:
                return _err("INVALID-TRANSACTION", str(exc), "transactions")
            try:
                amount_cents = _cents_of(line.get("amount"), "amount")
            except ValueError as exc:
                return _err("INVALID-TRANSACTION", str(exc), "transactions")
            if amount_cents <= 0:
                return _err("INVALID-TRANSACTION", "each transaction amount must be positive.", "transactions")
            status = line.get("status")
            if status not in CARD_STATUS_VALUES:
                return _err(
                    "INVALID-TRANSACTION",
                    f"transaction status must be one of {', '.join(CARD_STATUS_VALUES)}.",
                    "transactions",
                )
            lines.append(
                CardTransaction(
                    card_transaction_reference=reference,
                    posted_date=posted_date,
                    amount=_amount_from_cents(amount_cents),
                    status=status,
                )
            )
        try:
            read_instant = _parse_instant(read_at, "read_at")
        except ValueError as exc:
            return _err("INVALID-READ-AT", str(exc), "read_at")
        for line in lines:
            if read_instant.astimezone(ZONE).date() < _parse_calendar_date(line.posted_date):
                return _err(
                    "READ-BEFORE-POSTING",
                    f"read_at {read_at} precedes posted_date {line.posted_date} for transaction {line.card_transaction_reference}.",
                    "read_at",
                )
        if read_instant > _parse_instant(self.config.current_time):
            return _err(
                "READ-IN-FUTURE",
                f"read_at {read_at} is after the current instant {self.config.current_time}.",
                "read_at",
            )

        now = self._now()
        state = self.config.model_copy(deep=True)
        work = state.claims[claim_reference]
        if work.current_card_read_reference:
            previous = state.card_reads.get(work.current_card_read_reference)
            if previous is not None:
                previous.superseded = True
                _add_event(state, claim_reference, "PIN-SUPERSEDED", now, None, ["current_card_read_reference"], f"Card pin {previous.card_read_reference} superseded.")
        reference = _next_reference(state, "card_seq", f"CRD-{PLAN_YEAR}-", 4, state.card_reads)
        posted_lines = [line for line in lines if line.status == "POSTED"]
        total_cents = sum(_cents_of(line.amount) for line in posted_lines)
        state.card_reads[reference] = CardRead(
            card_read_reference=reference,
            claim_reference=claim_reference,
            claim_version=work.current_version,
            employee_number=employee_number,
            provider_name=claim.provider_name,
            service_date=service_date,
            transactions=lines,
            posted_count=len(posted_lines),
            total_posted_amount=_amount_from_cents(total_cents),
            read_at=read_at,
            pinned_at=now,
        )
        work.current_card_read_reference = reference
        changed = ["current_card_read_reference"]
        if work.state in ("DETERMINED", "PAID"):
            changed += _retire_downstream(state, work)
            work.state = "RECEIVED"
            changed.append("state")
        elif work.current_package_reference and not work.package_stale:
            work.package_stale = True
            changed.append("package_stale")
        _add_event(state, claim_reference, "CARD-READ-PINNED", now, None, changed, f"Card read {reference} pinned with {len(posted_lines)} posted line(s) totalling {_amount_from_cents(total_cents):.2f} USD.")
        self.config = state
        work = self.config.claims[claim_reference]
        return {
            "claim_reference": claim_reference,
            "state": work.state,
            "package_stale": work.package_stale,
            "card_read": _card_payload(self.config.card_reads[reference]),
        }

    def _gate(self, claim: ReimbursementClaim) -> dict:
        """Evaluate the submission gates for a claim against its complete current record."""
        coverage, receipt, card = _current_pins(self.config, claim)
        state_ok = claim.state in ("RECEIVED", "AWAITING-DOCS") or (
            claim.state == "IN-REVIEW" and claim.package_stale
        )
        filing_ok = _local_date_of(claim.filed_at) <= _parse_calendar_date(claim.filing_deadline)
        if coverage is None:
            coverage_pin = "MISSING"
        elif not _coverage_current(coverage, claim):
            coverage_pin = "STALE"
        else:
            coverage_pin = "PASS"
        standing = _coverage_payload(coverage)["eligibility_standing"] if coverage is not None else None
        if receipt is None:
            receipt_pin = "MISSING"
        elif not _receipt_current(receipt, claim):
            receipt_pin = "STALE"
        else:
            receipt_pin = "PASS"
        if receipt is None:
            substantiation = "MISSING"
        elif receipt.outcome != "ACCEPTED":
            substantiation = "REJECTED"
        elif _receipt_substantiates(receipt, claim):
            substantiation = "SUBSTANTIATED"
        else:
            substantiation = "MISMATCH"
        if card is None:
            card_pin = "MISSING"
        elif not _card_current(card, claim):
            card_pin = "STALE"
        else:
            card_pin = "PASS"
        checks = [
            {
                "check": "state",
                "result": "PASS" if state_ok else "FAIL",
                "detail": claim.state
                if state_ok
                else f"{claim.state} cannot be submitted; a fresh package is required",
            },
            {
                "check": "filing_window",
                "result": "PASS" if filing_ok else "FAIL",
                "detail": f"filed {_local_date_of(claim.filed_at).isoformat()}, deadline {claim.filing_deadline}",
            },
            {
                "check": "coverage_pin",
                "result": coverage_pin,
                "detail": coverage.coverage_read_reference if coverage is not None else "no coverage read pinned",
            },
            {
                "check": "coverage_standing",
                "result": "PASS" if standing == "ACTIVE" else "FAIL",
                "detail": f"{standing or 'NOT-ACTIVE'} on {claim.service_date}",
            },
            {
                "check": "receipt_pin",
                "result": receipt_pin,
                "detail": receipt.receipt_reference if receipt is not None else "no receipt read pinned",
            },
            {
                "check": "receipt_substantiation",
                "result": substantiation,
                "detail": "accepted receipt matches the claim version"
                if substantiation == "SUBSTANTIATED"
                else "the billed amount is not substantiated",
            },
            {
                "check": "card_pin",
                "result": card_pin,
                "detail": card.card_read_reference if card is not None else "no card read pinned",
            },
        ]
        ready = all(
            check["result"] in ("PASS", "SUBSTANTIATED")
            for check in checks
        )
        return {
            "ready": ready,
            "checks": checks,
            "coverage": coverage,
            "receipt": receipt,
            "card": card,
            "coverage_pin": coverage_pin,
            "receipt_pin": receipt_pin,
            "card_pin": card_pin,
            "substantiation": substantiation,
            "standing": standing,
            "state_ok": state_ok,
            "filing_ok": filing_ok,
        }

    @tool
    def get_submission_readiness(self, claim_reference: str) -> dict:
        """Show which submit-for-review gates pass or fail on the claim as it now stands.

        Pure read; changes nothing, including the state. Each check reports PASS, FAIL, MISSING,
        STALE, REJECTED, MISMATCH or SUBSTANTIATED with a short detail.

        Args:
            claim_reference: Claim to evaluate, e.g. CLM-2026-0001.

        Returns:
            claim_reference, state, ready, filing_deadline, current_local_date, the checks array in
            fixed order, and dispatch_ids (the pins that would be sent); or an error object.
        """
        if not isinstance(claim_reference, str) or claim_reference not in self.config.claims:
            return self._claim_not_found(claim_reference)
        claim = self._claim(claim_reference)
        gate = self._gate(claim)
        return {
            "claim_reference": claim_reference,
            "state": claim.state,
            "ready": gate["ready"],
            "filing_deadline": claim.filing_deadline,
            "current_local_date": self._local_today().isoformat(),
            "checks": gate["checks"],
            "dispatch_ids": {
                "coverage_read_reference": claim.current_coverage_read_reference,
                "receipt_reference": gate["receipt"].receipt_reference if gate["receipt"] is not None else None,
                "card_read_reference": claim.current_card_read_reference,
            },
        }

    @tool
    def submit_for_review(self, claim_reference: str, submission_note: Optional[str] = None) -> dict:
        """Dispatch the one numbered review package to the claims reviewer and move the claim to IN-REVIEW.

        Requires a submittable state, a filing inside the 90-day window, all three current pins
        matching the claim version, an ACTIVE coverage standing for the service date, an ACCEPTED
        receipt whose provider, service date and billed total equal the claim version, and a card
        read for the same employee, provider and service date. The package carries the billed
        amount and card posted total forward unchanged; no eligible amount or payout is computed.

        Args:
            claim_reference: Claim to submit, e.g. CLM-2026-0001.
            submission_note: Optional coordinator note carried to the reviewer and readable through
                get_claim, e.g. "Card charge matches the copay shown on the statement.".

        Returns:
            claim_reference, state, the package object with its package_reference and version, and
            any documents_request_closed; or an error object naming the failed gate.
        """
        if not isinstance(claim_reference, str) or claim_reference not in self.config.claims:
            return self._claim_not_found(claim_reference)
        if submission_note is not None and not isinstance(submission_note, str):
            return _err("INVALID-NOTE", "submission_note must be a string when supplied.", "submission_note")
        claim = self._claim(claim_reference)
        gate = self._gate(claim)
        if not gate["state_ok"]:
            return _err(
                "STATE-CONFLICT",
                f"Claim {claim_reference} is {claim.state} and cannot be submitted for review.",
                "claim_reference",
            )
        if not gate["filing_ok"]:
            return _err(
                "FILED-LATE",
                f"filed_at local date {_local_date_of(claim.filed_at).isoformat()} is later than the filing deadline {claim.filing_deadline}.",
                "claim_reference",
            )
        if gate["coverage_pin"] != "PASS":
            return _err(
                "STALE-PIN",
                f"No current coverage pin matches the claim version for employee {claim.employee_number} and service date {claim.service_date}.",
                "claim_reference",
            )
        if gate["standing"] != "ACTIVE":
            return _err(
                "COVERAGE-NOT-ACTIVE",
                f"Coverage read {claim.current_coverage_read_reference} does not stand ACTIVE for service date {claim.service_date}.",
                "claim_reference",
            )
        if gate["receipt_pin"] != "PASS":
            return _err(
                "STALE-PIN",
                f"No current receipt pin matches the claim version's provider {claim.provider_name} and service date {claim.service_date}.",
                "claim_reference",
            )
        if gate["receipt"].outcome != "ACCEPTED":
            return _err(
                "NO-ACCEPTED-RECEIPT",
                f"Receipt read {gate['receipt'].receipt_read_reference} is REJECTED; the billed amount is not substantiated.",
                "claim_reference",
            )
        if gate["substantiation"] != "SUBSTANTIATED":
            return _err(
                "RECEIPT-MISMATCH",
                f"Receipt {gate['receipt'].receipt_reference} confirms {gate['receipt'].confirmed_provider} on "
                f"{gate['receipt'].confirmed_service_date} for {gate['receipt'].confirmed_billed_total:.2f} USD, which does not match the claim version.",
                "claim_reference",
            )
        if gate["card_pin"] != "PASS":
            return _err(
                "CARD-READ-MISSING",
                f"No current card read covers employee {claim.employee_number} at {claim.provider_name} on {claim.service_date}.",
                "claim_reference",
            )

        now = self._now()
        state = self.config.model_copy(deep=True)
        work = state.claims[claim_reference]
        previous_version = 0
        for package in state.review_packages.values():
            if package.claim_reference == claim_reference:
                package.superseded = True
                previous_version = max(previous_version, package.package_version)
        version = previous_version + 1
        package_reference = f"PKG-{PLAN_YEAR}-{_claim_sequence(claim_reference)}-{version}"
        coverage = state.coverage_reads[work.current_coverage_read_reference]
        receipt = state.receipt_reads[work.current_receipt_read_reference]
        card = state.card_reads[work.current_card_read_reference]
        state.review_packages[package_reference] = ReviewPackage(
            package_reference=package_reference,
            package_version=version,
            claim_reference=claim_reference,
            claim_version=work.current_version,
            coverage_read_reference=coverage.coverage_read_reference,
            coverage_version=coverage.coverage_version,
            receipt_reference=receipt.receipt_reference,
            card_read_reference=card.card_read_reference,
            billed_amount=work.billed_amount,
            card_total_posted=card.total_posted_amount,
            submitted_at=now,
            submission_note=submission_note,
        )
        work.current_package_reference = package_reference
        work.package_stale = False
        closed = _close_open_request(state, work, now, "SUBMITTED")
        work.state = "IN-REVIEW"
        _add_event(
            state,
            claim_reference,
            "PACKAGE-SUBMITTED",
            now,
            None,
            ["state", "current_package_reference", "package_stale"],
            f"Review package {package_reference} submitted to the claims reviewer.",
        )
        self.config = state
        return {
            "claim_reference": claim_reference,
            "state": self.config.claims[claim_reference].state,
            "package": _package_payload(self.config.review_packages[package_reference]),
            "documents_request_closed": _request_payload(closed) if closed is not None else None,
        }

    @tool
    def return_for_documents(
        self,
        claim_reference: str,
        reason_code: ReturnReason,
        outstanding_documents: Optional[List[str]] = None,
        documents_due_date: Optional[str] = None,
        note: Optional[str] = None,
    ) -> dict:
        """Send the claim back for paperwork, or close it without payment on a return reason.

        REVIEWER-REQUESTED-DOCS moves the claim to AWAITING-DOCS with a documents request whose
        due date defaults to 14 days after the current America/New_York date (2026-08-03 at the
        opening instant); that chase date is not fatal while the 90-day filing deadline stands.
        EMPLOYEE-WITHDREW, DUPLICATE-CLAIM and SERVICE-NOT-COVERED move the claim to RETURNED,
        which is terminal and non-paying and does not block a new claim. Pins stay readable; no
        determination is created.

        Args:
            claim_reference: Claim to return, e.g. CLM-2026-0001.
            reason_code: REVIEWER-REQUESTED-DOCS, EMPLOYEE-WITHDREW, DUPLICATE-CLAIM or
                SERVICE-NOT-COVERED.
            outstanding_documents: Documents the employee must supply; defaults to the standard
                itemized-statement wording.
            documents_due_date: Chase date YYYY-MM-DD; defaults to 14 days after the current date.
            note: Short note recorded on the request and the event trail.

        Returns:
            claim_reference, state, package_stale, filing_deadline, filing_deadline_note and the
            documents_request object or null; or an error object when the claim cannot be returned.
        """
        if not isinstance(claim_reference, str) or claim_reference not in self.config.claims:
            return self._claim_not_found(claim_reference)
        claim = self._claim(claim_reference)
        if reason_code not in RETURN_REASON_VALUES:
            return _err(
                "INVALID-REASON",
                f"reason_code must be one of {', '.join(RETURN_REASON_VALUES)}.",
                "reason_code",
            )
        if claim.state in ("DETERMINED", "PAID"):
            return _err(
                "STATE-CONFLICT",
                f"Claim {claim_reference} is {claim.state} and cannot be returned for documents; correct the claim or pin superseding reads.",
                "claim_reference",
            )
        if claim.state == "RETURNED":
            return _err(
                "STATE-CONFLICT",
                f"Claim {claim_reference} is RETURNED and already closed; a fresh claim is required.",
                "claim_reference",
            )
        if note is not None and not isinstance(note, str):
            return _err("INVALID-NOTE", "note must be a string when supplied.", "note")
        documents = None
        if outstanding_documents is not None:
            if not isinstance(outstanding_documents, list) or not all(
                isinstance(item, str) and item.strip() for item in outstanding_documents
            ):
                return _err(
                    "INVALID-DOCUMENTS",
                    "outstanding_documents must be a list of non-blank document descriptions.",
                    "outstanding_documents",
                )
            documents = list(outstanding_documents)
        today = self._local_today()
        due_date = documents_due_date
        if due_date is not None:
            try:
                due = _parse_calendar_date(due_date, "documents_due_date")
            except ValueError as exc:
                return _err("INVALID-DUE-DATE", str(exc), "documents_due_date")
            if due < today:
                return _err(
                    "INVALID-DUE-DATE",
                    f"documents_due_date {due_date} precedes the current America/New_York date {today.isoformat()}.",
                    "documents_due_date",
                )

        now = self._now()
        state = self.config.model_copy(deep=True)
        work = state.claims[claim_reference]
        closed = _close_open_request(state, work, now, "CLOSED")
        request_reference = None
        if reason_code == "REVIEWER-REQUESTED-DOCS":
            documents = documents or ["Itemized statement showing provider, service date and billed total"]
            due_date = due_date or _default_due_date(today)
            request_reference = _next_reference(state, "request_seq", f"DRQ-{PLAN_YEAR}-", 4, state.documents_requests)
            state.documents_requests[request_reference] = DocumentsRequest(
                request_reference=request_reference,
                claim_reference=claim_reference,
                reason_code="DOCUMENT-REQUESTED",
                outstanding_documents=documents,
                documents_due_date=due_date,
                requested_at=now,
                note=note,
            )
            work.documents_request_references.append(request_reference)
            work.state = "AWAITING-DOCS"
            _add_event(
                state,
                claim_reference,
                "DOCUMENTS-REQUESTED",
                now,
                reason_code,
                ["state", "documents_requests"],
                f"Documents request {request_reference} opened (due {due_date}).",
            )
        else:
            work.state = "RETURNED"
            _add_event(
                state,
                claim_reference,
                "CLAIM-RETURNED",
                now,
                reason_code,
                ["state"],
                f"Claim {claim_reference} returned without payment ({reason_code}).",
            )
        if work.current_package_reference and not work.package_stale:
            work.package_stale = True
        self.config = state
        work = self.config.claims[claim_reference]
        request = self.config.documents_requests.get(request_reference) if request_reference else None
        return {
            "claim_reference": claim_reference,
            "state": work.state,
            "package_stale": work.package_stale,
            "filing_deadline": work.filing_deadline,
            "filing_deadline_note": (
                f"Documents arriving after the chase date are still accepted until the 90-day filing deadline {work.filing_deadline}."
            ),
            "documents_request": _request_payload(request) if request is not None else None,
        }

    @tool
    def record_determination_read(
        self,
        claim_reference: str,
        determination_reference: str,
        determination_version: int,
        package_version: int,
        outcome: DeterminationOutcome,
        approved_amount: float,
        employee_review_deadline: str,
        issued_at: Annotated[str, Field(json_schema_extra={"format": "date-time"})],
    ) -> dict:
        """Mirror the claims reviewer's numbered determination and move the claim to DETERMINED.

        The claim must be IN-REVIEW on its current, fresh package. The approved amount is the
        reviewer's value, never recomputed here, and cannot exceed the package billed amount. The
        employee review deadline is stored and returned verbatim and is never recomputed or
        extended. A superseding determination must carry a higher version.

        Args:
            claim_reference: Claim being determined, e.g. CLM-2026-0001.
            determination_reference: ReviewDesk's determination reference as issued, e.g. DET-2026-0001.
            determination_version: Determination version number as issued; must exceed the current
                one for a superseding determination.
            package_version: Package version the determination rests on; must equal the claim's
                current package version.
            outcome: APPROVED or DENIED as issued by the reviewer.
            approved_amount: Approved payout in USD to the cent as stated by the reviewer, e.g. 338.00.
            employee_review_deadline: Deadline for the employee to ask for review, YYYY-MM-DD, e.g.
                2026-08-19; stored verbatim.
            issued_at: Instant the reviewer issued the determination, ISO-8601 with offset; not
                before the package submission and not after the current instant.

        Returns:
            claim_reference, state and the determination mirror; or an error object naming the
            failed precondition.
        """
        if not isinstance(claim_reference, str) or claim_reference not in self.config.claims:
            return self._claim_not_found(claim_reference)
        claim = self._claim(claim_reference)
        if claim.state != "IN-REVIEW":
            return _err(
                "STATE-CONFLICT",
                f"Claim {claim_reference} is {claim.state}; a determination can only be read while it is IN-REVIEW.",
                "claim_reference",
            )
        if not isinstance(determination_reference, str) or not determination_reference.strip():
            return _err(
                "INVALID-DETERMINATION-REFERENCE",
                "determination_reference must be a non-blank reference as issued by the reviewer.",
                "determination_reference",
            )
        if isinstance(determination_version, bool) or not isinstance(determination_version, int) or determination_version < 1:
            return _err("INVALID-DETERMINATION-VERSION", "determination_version must be an integer of at least 1.", "determination_version")
        determination_key = f"{claim_reference}#{determination_version}"
        if determination_key in self.config.determination_reads:
            return _err(
                "DETERMINATION-VERSION-CONFLICT",
                f"Claim {claim_reference} already holds determination version {determination_version}; a superseding determination must carry a higher version.",
                "determination_version",
            )
        package = self.config.review_packages.get(claim.current_package_reference) if claim.current_package_reference else None
        if package is None:
            return _err(
                "PACKAGE-MISMATCH",
                f"Claim {claim_reference} holds no review package for a determination to rest on.",
                "package_version",
            )
        if isinstance(package_version, bool) or not isinstance(package_version, int) or package_version != package.package_version:
            return _err(
                "PACKAGE-MISMATCH",
                f"Package version {package_version!r} is not the claim's current package (current: {package.package_version}).",
                "package_version",
            )
        if claim.package_stale or package.claim_version != claim.current_version:
            return _err(
                "PACKAGE-MISMATCH",
                f"Package version {package.package_version} is stale; a fresh package version is required before a determination can be read.",
                "package_version",
            )
        current_determination = (
            self.config.determination_reads.get(claim.current_determination_reference)
            if claim.current_determination_reference
            else None
        )
        if current_determination is not None and determination_version <= current_determination.determination_version:
            return _err(
                "DETERMINATION-VERSION-CONFLICT",
                f"determination_version {determination_version} must exceed the current determination version {current_determination.determination_version}.",
                "determination_version",
            )
        for read in self.config.determination_reads.values():
            if read.determination_reference == determination_reference and read.claim_reference != claim_reference:
                return _err(
                    "DETERMINATION-REFERENCE-CONFLICT",
                    f"Determination {determination_reference} belongs to claim {read.claim_reference}.",
                    "determination_reference",
                )
        if outcome not in ("APPROVED", "DENIED"):
            return _err("INVALID-OUTCOME", "outcome must be APPROVED or DENIED.", "outcome")
        try:
            approved_cents = _cents_of(approved_amount, "approved_amount")
        except ValueError as exc:
            return _err("INVALID-AMOUNT", str(exc), "approved_amount")
        if approved_cents < 0:
            return _err("INVALID-AMOUNT", "approved_amount must be zero or more.", "approved_amount")
        if approved_cents > _cents_of(package.billed_amount):
            return _err(
                "AMOUNT-EXCEEDS-BILLED",
                f"approved_amount {approved_amount} exceeds the package billed amount {package.billed_amount:.2f} USD.",
                "approved_amount",
            )
        if outcome == "DENIED" and approved_cents != 0:
            return _err(
                "INVALID-AMOUNT",
                "a DENIED determination must carry an approved_amount of 0.00.",
                "approved_amount",
            )
        try:
            deadline = _parse_calendar_date(employee_review_deadline, "employee_review_deadline")
        except ValueError as exc:
            return _err("INVALID-DEADLINE", str(exc), "employee_review_deadline")
        try:
            issued = _parse_instant(issued_at, "issued_at")
        except ValueError as exc:
            return _err("INVALID-ISSUED-AT", str(exc), "issued_at")
        if issued < _parse_instant(package.submitted_at):
            return _err(
                "DETERMINATION-BEFORE-SUBMISSION",
                f"issued_at {issued_at} precedes the package submission {package.submitted_at}.",
                "issued_at",
            )
        if issued > _parse_instant(self.config.current_time):
            return _err(
                "DETERMINATION-IN-FUTURE",
                f"issued_at {issued_at} is after the current instant {self.config.current_time}.",
                "issued_at",
            )
        if deadline < issued.astimezone(ZONE).date():
            return _err(
                "INVALID-DEADLINE",
                f"employee_review_deadline {employee_review_deadline} precedes the issuance date {issued.astimezone(ZONE).date().isoformat()}.",
                "employee_review_deadline",
            )

        now = self._now()
        state = self.config.model_copy(deep=True)
        work = state.claims[claim_reference]
        if work.current_determination_reference:
            previous = state.determination_reads.get(work.current_determination_reference)
            if previous is not None:
                previous.superseded = True
                _add_event(state, claim_reference, "PIN-SUPERSEDED", now, None, ["current_determination_reference"], f"Determination {previous.determination_reference} v{previous.determination_version} superseded.")
        state.determination_reads[determination_key] = DeterminationRead(
            determination_reference=determination_reference,
            determination_version=determination_version,
            claim_reference=claim_reference,
            package_version=package.package_version,
            outcome=outcome,
            approved_amount=_amount_from_cents(approved_cents),
            employee_review_deadline=employee_review_deadline,
            issued_at=issued_at,
            read_at=now,
        )
        work.current_determination_reference = determination_key
        work.state = "DETERMINED"
        _add_event(
            state,
            claim_reference,
            "DETERMINATION-READ",
            now,
            outcome,
            ["state", "current_determination_reference"],
            f"Determination {determination_reference} v{determination_version} read ({outcome}, {_amount_from_cents(approved_cents):.2f} USD).",
        )
        self.config = state
        return {
            "claim_reference": claim_reference,
            "state": self.config.claims[claim_reference].state,
            "determination": _determination_payload(self.config.determination_reads[determination_key]),
        }

    @tool
    def record_payment_read(
        self,
        claim_reference: str,
        payment_reference: str,
        determination_version: int,
        paid_amount: float,
        payment_date: str,
        run_date: str,
    ) -> dict:
        """Mirror the reimbursement accountant's posted payment and move the claim to PAID.

        The claim must be DETERMINED on its current, non-superseded APPROVED determination. The
        paid amount is the accountant's value, never recomputed here, and cannot exceed the
        approved amount. Dates are America/New_York calendar dates and cannot be in the future or
        precede the determination's issuance date. A payment reference is mirrored once only: a
        reference already recorded is refused, and a claim that already carries a live posted
        payment must be corrected and re-determined before another payment is read.

        Args:
            claim_reference: Claim being paid, e.g. CLM-2026-0001.
            payment_reference: PayoutBook's payment reference as posted, e.g. PMT-2026-0001.
            determination_version: Determination version the payment was made against; must be the
                claim's current one.
            paid_amount: Amount paid in USD to the cent, e.g. 338.00.
            payment_date: Calendar date the payment posted, YYYY-MM-DD, e.g. 2026-07-23.
            run_date: Payment-run date the payment belongs to, YYYY-MM-DD, e.g. 2026-07-23.

        Returns:
            claim_reference, state and the payment mirror; or an error object naming the failed
            precondition.
        """
        if not isinstance(claim_reference, str) or claim_reference not in self.config.claims:
            return self._claim_not_found(claim_reference)
        claim = self._claim(claim_reference)
        if claim.state != "DETERMINED":
            return _err(
                "STATE-CONFLICT",
                f"Claim {claim_reference} is {claim.state}; a payment can only be read while it is DETERMINED.",
                "claim_reference",
            )
        if not isinstance(payment_reference, str) or not payment_reference.strip():
            return _err("INVALID-PAYMENT-REFERENCE", "payment_reference must be a non-blank reference as posted.", "payment_reference")
        existing = self.config.payment_reads.get(payment_reference)
        if existing is not None:
            return _err(
                "PAYMENT-REFERENCE-CONFLICT",
                f"Payment {payment_reference} is already mirrored for claim {existing.claim_reference}; a payment reference is recorded once.",
                "payment_reference",
            )
        for read in self.config.payment_reads.values():
            if read.claim_reference == claim_reference and not read.stale:
                return _err(
                    "PAYMENT-ALREADY-POSTED",
                    f"Claim {claim_reference} already carries posted payment {read.payment_reference}; correct the claim and obtain a superseding determination before reading another payment.",
                    "payment_reference",
                )
        determination = (
            self.config.determination_reads.get(claim.current_determination_reference)
            if claim.current_determination_reference
            else None
        )
        if determination is None:
            return _err(
                "NO-DETERMINATION",
                f"Claim {claim_reference} holds no determination for a payment to rest on.",
                "claim_reference",
            )
        if isinstance(determination_version, bool) or not isinstance(determination_version, int) or determination_version != determination.determination_version:
            return _err(
                "DETERMINATION-SUPERSEDED",
                f"Determination version {determination_version!r} is superseded; the current version is {determination.determination_version}.",
                "determination_version",
            )
        if determination.superseded:
            return _err(
                "DETERMINATION-SUPERSEDED",
                f"Determination {determination.determination_reference} v{determination.determination_version} is superseded.",
                "determination_version",
            )
        if determination.outcome != "APPROVED":
            return _err(
                "DETERMINATION-NOT-PAYABLE",
                f"Determination {determination.determination_reference} is DENIED and carries no payable amount.",
                "claim_reference",
            )
        try:
            paid_cents = _cents_of(paid_amount, "paid_amount")
        except ValueError as exc:
            return _err("INVALID-AMOUNT", str(exc), "paid_amount")
        if paid_cents <= 0:
            return _err("INVALID-AMOUNT", "paid_amount must be positive.", "paid_amount")
        if paid_cents > _cents_of(determination.approved_amount):
            return _err(
                "AMOUNT-EXCEEDS-APPROVED",
                f"paid_amount {paid_amount} exceeds the approved amount {determination.approved_amount:.2f} USD.",
                "paid_amount",
            )
        try:
            paid_day = _parse_calendar_date(payment_date, "payment_date")
            run_day = _parse_calendar_date(run_date, "run_date")
        except ValueError as exc:
            return _err("INVALID-DATE", str(exc), "payment_date")
        today = self._local_today()
        if paid_day > today:
            return _err(
                "PAYMENT-IN-FUTURE",
                f"payment_date {payment_date} is after the current America/New_York date {today.isoformat()}.",
                "payment_date",
            )
        if run_day > today:
            return _err(
                "PAYMENT-IN-FUTURE",
                f"run_date {run_date} is after the current America/New_York date {today.isoformat()}.",
                "run_date",
            )
        issued_day = _local_date_of(determination.issued_at)
        if paid_day < issued_day:
            return _err(
                "PAYMENT-BEFORE-DETERMINATION",
                f"payment_date {payment_date} precedes the determination issuance date {issued_day.isoformat()}.",
                "payment_date",
            )

        now = self._now()
        state = self.config.model_copy(deep=True)
        work = state.claims[claim_reference]
        state.payment_reads[payment_reference] = PaymentRead(
            payment_reference=payment_reference,
            claim_reference=claim_reference,
            determination_version=determination.determination_version,
            paid_amount=_amount_from_cents(paid_cents),
            payment_date=payment_date,
            run_date=run_date,
            read_at=now,
        )
        work.current_payment_reference = payment_reference
        work.state = "PAID"
        _add_event(
            state,
            claim_reference,
            "PAYMENT-READ",
            now,
            None,
            ["state", "current_payment_reference"],
            f"Payment {payment_reference} of {_amount_from_cents(paid_cents):.2f} USD read as posted on {payment_date}.",
        )
        self.config = state
        return {
            "claim_reference": claim_reference,
            "state": self.config.claims[claim_reference].state,
            "payment": _payment_payload(self.config.payment_reads[payment_reference]),
        }

    @tool
    def list_claim_events(self, claim_reference: str, limit: int = 50, offset: int = 0) -> dict:
        """Read the append-only event trail of one claim, oldest event first.

        Pure read; the trail is never edited or deleted, including after the claim is PAID or
        RETURNED.

        Args:
            claim_reference: Claim whose trail is read, e.g. CLM-2026-0001.
            limit: Page size, 1-200. Defaults to 50.
            offset: Number of events to skip. Defaults to 0.

        Returns:
            items (each with event_id, event_type, occurred_at, local_date, reason_code,
            changed_fields and summary), total, limit and offset; or an error object.
        """
        if not isinstance(claim_reference, str) or claim_reference not in self.config.claims:
            return self._claim_not_found(claim_reference)
        if isinstance(limit, bool) or not isinstance(limit, int) or limit < 1 or limit > 200:
            return _err("INVALID-FILTER", "limit must be an integer from 1 to 200.", "limit")
        if isinstance(offset, bool) or not isinstance(offset, int) or offset < 0:
            return _err("INVALID-FILTER", "offset must be a non-negative integer.", "offset")
        events = sorted(
            (e for e in self.config.claim_events.values() if e.claim_reference == claim_reference),
            key=lambda e: (_parse_instant(e.occurred_at), e.event_id),
        )
        return {
            "items": [_event_payload(e) for e in events[offset : offset + limit]],
            "total": len(events),
            "limit": limit,
            "offset": offset,
        }

    @tool
    def get_reference_data(self) -> dict:
        """Serve the closed catalogs and plan constants the coordinator needs to supply valid codes.

        Pure read of local reference data; no parameters and no state change. Dates in
        plan_constants are derived from current_time.

        Returns:
            claim_states, plan_codes with descriptions, coverage_statuses, document_outcomes,
            document_rejection_reasons, card_transaction_statuses, submission_refusal_codes,
            return_reasons, correction_reason_codes, service_types and plan_constants.
        """
        today = self._local_today()
        next_run = today + timedelta(days=(3 - today.weekday()) % 7)
        return {
            "claim_states": list(CLAIM_STATES),
            "plan_codes": [
                {"code": "MED-CHOICE", "description": "medical"},
                {"code": "FSA-HLTH", "description": "health FSA"},
                {"code": "FSA-DEP", "description": "dependent-care FSA"},
            ],
            "coverage_statuses": list(COVERAGE_STATUS_VALUES),
            "document_outcomes": list(DOCUMENT_OUTCOME_VALUES),
            "document_rejection_reasons": list(REJECTION_REASON_VALUES),
            "card_transaction_statuses": list(CARD_STATUS_VALUES),
            "submission_refusal_codes": [
                "COVERAGE-NOT-ACTIVE",
                "NO-ACCEPTED-RECEIPT",
                "RECEIPT-MISMATCH",
                "CARD-READ-MISSING",
                "STALE-PIN",
                "FILED-LATE",
                "SERVICE-OUTSIDE-PLAN-YEAR",
                "DUPLICATE-SERVICE",
                "STATE-CONFLICT",
            ],
            "return_reasons": list(RETURN_REASON_VALUES),
            "correction_reason_codes": list(CORRECTION_REASON_VALUES),
            "service_types": list(SERVICE_TYPE_VALUES),
            "plan_constants": {
                "plan_year_start": PLAN_YEAR_START.isoformat(),
                "plan_year_end": PLAN_YEAR_END.isoformat(),
                "fsa_service_cutoff": FSA_SERVICE_CUTOFF,
                "filing_window_days": FILING_WINDOW_DAYS,
                "documents_window_days": DOCUMENTS_WINDOW_DAYS,
                "payment_run_weekday": PAYMENT_RUN_WEEKDAY,
                "next_payment_run": next_run.isoformat(),
                "time_zone": "America/New_York",
                "current_local_date": today.isoformat(),
            },
        }


# --- authoring hook -------------------------------------------------------


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Validate the domain invariants Seed/Advance authors could break."""
    claims = after.get("claims") or {}
    versions = after.get("claim_versions") or {}
    coverage_reads = after.get("coverage_reads") or {}
    receipt_reads = after.get("receipt_reads") or {}
    card_reads = after.get("card_reads") or {}
    packages = after.get("review_packages") or {}
    determinations = after.get("determination_reads") or {}
    payments = after.get("payment_reads") or {}
    requests = after.get("documents_requests") or {}
    events = after.get("claim_events") or {}

    for key, claim in claims.items():
        reference = claim.get("claim_reference")
        if reference != key:
            raise ValueError(f"claim {key}: claim_reference must equal its key {key!r}, got {reference!r}")
        current_key = f"{key}#{claim.get('current_version')}"
        version = versions.get(current_key)
        if version is None:
            raise ValueError(
                f"claim {key}: current_version {claim.get('current_version')} has no claim version record {current_key}; "
                "author the matching version row"
            )
        for field in ("employee_number", "service_date", "provider_name", "billed_amount"):
            if version.get(field) != claim.get(field):
                raise ValueError(
                    f"claim {key}: {field} {claim.get(field)!r} does not match current version {current_key} "
                    f"value {version.get(field)!r}; the header must mirror its current version"
                )
        expected_deadline = _filing_deadline(claim.get("service_date"))
        if claim.get("filing_deadline") != expected_deadline:
            raise ValueError(
                f"claim {key}: filing_deadline {claim.get('filing_deadline')!r} must be service_date + 90 days "
                f"({expected_deadline})"
            )
        for pointer, table, label in (
            ("current_coverage_read_reference", coverage_reads, "coverage read"),
            ("current_receipt_read_reference", receipt_reads, "receipt read"),
            ("current_card_read_reference", card_reads, "card read"),
            ("current_package_reference", packages, "review package"),
            ("current_determination_reference", determinations, "determination"),
            ("current_payment_reference", payments, "payment"),
        ):
            target = claim.get(pointer)
            if target is None:
                continue
            row = table.get(target)
            if row is None:
                raise ValueError(f"claim {key}: {pointer} {target!r} has no {label} record")
            if row.get("claim_reference") != key:
                raise ValueError(
                    f"claim {key}: {label} {target!r} belongs to claim {row.get('claim_reference')!r}"
                )
        for request_reference in claim.get("documents_request_references") or []:
            row = requests.get(request_reference)
            if row is None:
                raise ValueError(f"claim {key}: documents request {request_reference!r} does not exist")
            if row.get("claim_reference") != key:
                raise ValueError(
                    f"claim {key}: documents request {request_reference!r} belongs to claim {row.get('claim_reference')!r}"
                )
        if claim.get("state") == "PAID" and not claim.get("current_payment_reference"):
            raise ValueError(f"claim {key}: state PAID requires a current payment reference")
        if claim.get("state") == "DETERMINED" and not claim.get("current_determination_reference"):
            raise ValueError(f"claim {key}: state DETERMINED requires a current determination reference")

    payment_pointers: Dict[str, str] = {}
    for key, claim in claims.items():
        pointer = claim.get("current_payment_reference")
        if not pointer:
            continue
        owner = payment_pointers.get(pointer)
        if owner is not None:
            raise ValueError(
                f"claim {key}: current_payment_reference {pointer!r} is already the payment of claim {owner!r}; "
                "a payment mirror belongs to exactly one claim"
            )
        payment_pointers[pointer] = key

    for key, payment in payments.items():
        if payment.get("payment_reference") != key:
            raise ValueError(f"payment {key}: payment_reference must equal its key")
        if payment.get("claim_reference") not in claims:
            raise ValueError(
                f"payment {key}: claim_reference {payment.get('claim_reference')!r} does not exist"
            )
        determination = determinations.get(
            f"{payment.get('claim_reference')}#{payment.get('determination_version')}"
        )
        if determination is None:
            match = [
                d
                for d in determinations.values()
                if d.get("claim_reference") == payment.get("claim_reference")
                and d.get("determination_version") == payment.get("determination_version")
            ]
            if not match:
                raise ValueError(
                    f"payment {key}: no determination version {payment.get('determination_version')} on file for claim "
                    f"{payment.get('claim_reference')!r}"
                )
            determination = match[0]
        if _cents_of(payment.get("paid_amount")) > _cents_of(determination.get("approved_amount")):
            raise ValueError(
                f"payment {key}: paid_amount {payment.get('paid_amount')} exceeds the approved amount "
                f"{determination.get('approved_amount')}"
            )

    for key, determination in determinations.items():
        reference = determination.get("determination_reference")
        owner = determination.get("claim_reference")
        version = determination.get("determination_version")
        if key not in {reference, f"{owner}#{version}"}:
            raise ValueError(
                f"determination {key}: store the row under its determination_reference {reference!r} "
                f"or {owner}#{version}, so every determination version stays readable"
            )
        if owner not in claims:
            raise ValueError(
                f"determination {key}: claim_reference {owner!r} does not exist"
            )

    for key, event in events.items():
        if event.get("event_id") != key:
            raise ValueError(f"event {key}: event_id must equal its key")
        if event.get("claim_reference") not in claims:
            raise ValueError(f"event {key}: claim_reference {event.get('claim_reference')!r} does not exist")


DATABASE_SCHEMA = [
    ClaimVersion,
    CoverageRead,
    ReceiptRead,
    CardTransaction,
    CardRead,
    ReviewPackage,
    DeterminationRead,
    PaymentRead,
    DocumentsRequest,
    ClaimEvent,
    ReimbursementClaim,
    ClaimDeskState,
]

TOOL_CLASS = ClaimDesk
