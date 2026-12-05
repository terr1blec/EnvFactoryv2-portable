"""ReviewDesk - Harlow Foods' health-FSA claims review desk (BenefitsOffice ecosystem)."""

from datetime import date, datetime, timedelta
from decimal import Decimal
from typing import Annotated, Dict, List, Literal, Optional, Union
from zoneinfo import ZoneInfo

from pydantic import BaseModel, Field

from src.utils.decorator import tool

# --------------------------------------------------------------------------------------
# constants
# --------------------------------------------------------------------------------------
NY = ZoneInfo("America/New_York")
CENTS = Decimal("0.01")
PLAN_YEAR = 2026
PLAN_START = date(2026, 1, 1)
PLAN_END = date(2026, 12, 31)
FILING_WINDOW_DAYS = 90
REVIEW_WINDOW_DAYS = 30
ISSUER = "claims_reviewer"

PLAN_CODES = ("MED-CHOICE", "FSA-HLTH", "FSA-DEP")
COVERAGE_STATUSES = ("ACTIVE", "PENDING", "TERMINATED")
SERVICE_TYPES = (
    "URGENT_CARE",
    "PHYSICIAN_OFFICE",
    "HOSPITAL_OUTPATIENT",
    "LAB",
    "PRESCRIPTION",
    "DENTAL",
    "VISION",
    "TELEHEALTH",
)
SUPERSESSION_REASONS = (
    "CARD_CHARGE_CORRECTED",
    "CARD_CHARGE_VOIDED",
    "PRIOR_PAYMENT_DISCOVERED",
    "RECEIPT_REPLACED",
    "COVERAGE_CORRECTED",
    "HEADER_CORRECTED",
    "ARITHMETIC_CORRECTION",
)
WITHDRAWAL_REASONS = (
    "ISSUED_IN_ERROR",
    "WRONG_EMPLOYEE",
    "WRONG_CLAIM",
    "DUPLICATE_OF_EXISTING_DETERMINATION",
)

CardLineInput = Dict[str, Union[str, int, float, bool, None]]
CardReadInput = Dict[str, Union[str, int, float, bool, None, List[CardLineInput]]]
ReadInput = Dict[str, Union[str, int, float, bool, None]]


# --------------------------------------------------------------------------------------
# parsing / formatting helpers
# --------------------------------------------------------------------------------------
class _Invalid(ValueError):
    def __init__(self, field: str, message: str):
        super().__init__(message)
        self.field = field
        self.message = message


def _err(code: str, message: str, field: Optional[str] = None) -> dict:
    error: Dict[str, Union[str, None]] = {"code": code, "message": message}
    if field is not None:
        error["field"] = field
    return {"success": False, "error": error}


def _text(value, field: str, required: bool = True) -> Optional[str]:
    if value is None:
        if required:
            raise _Invalid(field, field + " is required.")
        return None
    if not isinstance(value, str):
        raise _Invalid(field, field + " must be a string.")
    return value


def _int(value, field: str, minimum: Optional[int] = None, maximum: Optional[int] = None) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise _Invalid(field, field + " must be an integer.")
    if minimum is not None and value < minimum:
        raise _Invalid(field, field + " must be at least " + str(minimum) + ".")
    if maximum is not None and value > maximum:
        raise _Invalid(field, field + " must be at most " + str(maximum) + ".")
    return value


def _money(value, field: str) -> Decimal:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise _Invalid(field, field + " must be a JSON number of USD to the cent.")
    amount = Decimal(str(value))
    if not amount.is_finite():
        raise _Invalid(field, field + " must be a finite amount.")
    if amount < 0:
        raise _Invalid(field, field + " must not be negative.")
    if amount > Decimal("1000000000"):
        raise _Invalid(field, field + " is out of range.")
    if -amount.as_tuple().exponent > 2:
        raise _Invalid(field, field + " must have at most two decimal places.")
    return amount.quantize(CENTS)


def _date(value, field: str) -> date:
    if not isinstance(value, str):
        raise _Invalid(field, field + " must be a YYYY-MM-DD calendar date.")
    try:
        parsed = date.fromisoformat(value)
    except ValueError:
        raise _Invalid(field, field + " must be a YYYY-MM-DD calendar date.")
    if parsed.isoformat() != value:
        raise _Invalid(field, field + " must be a YYYY-MM-DD calendar date.")
    return parsed


def _instant(value, field: str) -> datetime:
    if not isinstance(value, str):
        raise _Invalid(field, field + " must be an ISO-8601 instant.")
    text = value.strip()
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        raise _Invalid(field, field + " must be an ISO-8601 instant with an offset.")
    if parsed.tzinfo is None:
        raise _Invalid(field, field + " must carry a timezone offset.")
    return parsed


def _d(value) -> Decimal:
    return Decimal(str(value)).quantize(CENTS)


def _f(value) -> float:
    return float(Decimal(str(value)).quantize(CENTS))


# --------------------------------------------------------------------------------------
# state models
# --------------------------------------------------------------------------------------
class CoverageRead(BaseModel):
    coverage_version: str = Field(description="CoverageBook coverage version identifier.")
    coverage_status: Literal["ACTIVE", "PENDING", "TERMINATED"] = Field(description="Coverage status for the plan year.")
    coverage_effective_date: str = Field(description="First date of coverage, YYYY-MM-DD.")
    coverage_termination_date: Optional[str] = Field(default=None, description="Last date of coverage, YYYY-MM-DD, or null.")
    health_fsa_election_usd: float = Field(ge=0, description="Health-FSA election for the plan year, USD.")
    read_at: str = Field(description="Instant CoverageBook produced the read.")


class ReceiptRead(BaseModel):
    receipt_reference: str = Field(description="ReceiptVault receipt reference.")
    receipt_outcome: Literal["ACCEPTED", "REJECTED"] = Field(description="Document clerk outcome.")
    confirmed_provider: str = Field(description="Provider confirmed on the document.")
    confirmed_service_date: str = Field(description="Service date confirmed on the document, YYYY-MM-DD.")
    confirmed_billed_total_usd: float = Field(ge=0, description="Billed total confirmed on the document, USD.")
    read_at: str = Field(description="Instant the receipt read was taken.")


class PlanYearPaidRead(BaseModel):
    plan_year_paid_read_reference: str = Field(description="Local identity, PYP-YYYY-nnnn.")
    plan_year_reimbursed_usd: float = Field(ge=0, description="Plan-year amount already reimbursed per the payout ledger.")
    source_reference: str = Field(description="PayoutBook ledger reference for the figure.")
    read_at: str = Field(description="Instant the read was taken.")


class CardLine(BaseModel):
    transaction_reference: str = Field(description="CardLedger transaction reference.")
    merchant_name: str = Field(description="Merchant named on the card line.")
    posted_date: str = Field(description="Posted date, YYYY-MM-DD.")
    amount_usd: float = Field(ge=0, description="Posted amount, USD.")
    status: Literal["POSTED", "CORRECTED", "VOIDED"] = Field(description="Card line status.")


class CardRead(BaseModel):
    card_read_reference: str = Field(description="CardLedger card read reference.")
    submission_reference: str = Field(description="Case the read was pinned to.")
    read_at: str = Field(description="Instant CardLedger produced the read.")
    transactions: List[CardLine] = Field(default_factory=list, description="Card charge lines in the read.")
    card_total_posted_usd: float = Field(default=0.0, ge=0, description="Sum of POSTED line amounts.")
    recorded_at: str = Field(description="Instant the read was recorded on this desk.")


class PriorReimbursementRead(BaseModel):
    prior_read_reference: str = Field(description="Local identity, PRR-YYYY-nnnn.")
    submission_reference: str = Field(description="Case the read was taken for.")
    employee_number: str = Field(description="Employee number taken from the submission.")
    service_date: str = Field(description="Service date taken from the submission.")
    claim_reference: str = Field(description="Claim the payout ledger attributes the payment to.")
    source_reference: str = Field(description="PayoutBook payment reference or none-on-file basis reference.")
    paid_amount_usd: float = Field(ge=0, description="Amount already reimbursed, USD.")
    payment_date: Optional[str] = Field(default=None, description="Date the prior payment posted, YYYY-MM-DD.")
    status: Literal["POSTED", "VOIDED"] = Field(default="POSTED", description="Read status.")
    read_at: str = Field(description="Instant the read was recorded.")
    voided_at: Optional[str] = Field(default=None, description="Instant the read was voided.")
    void_reason: Optional[str] = Field(default=None, description="Reviewer's stated void reason.")
    note: Optional[str] = Field(default=None, description="Reviewer note retained with the read.")


class DeterminationVersion(BaseModel):
    version_number: int = Field(ge=1, description="1-based position in the chain.")
    determination_reference: str = Field(description="Chain this snapshot belongs to.")
    standing: Literal["LIVE", "SUPERSEDED", "WITHDRAWN"] = Field(default="LIVE", description="Per-version standing.")
    supersedes_version: Optional[int] = Field(default=None, description="Version this snapshot replaces.")
    supersession_reason_code: Optional[str] = Field(default=None, description="Why the version was issued.")
    basis_submission_reference: str = Field(description="ReviewDesk submission the version was computed from.")
    claim_version: int = Field(ge=1, description="ClaimDesk claim version carried on the basis submission.")
    employee_display_name: str = Field(default="", description="Employee name on the basis header when this version was computed.")
    filed_at: str = Field(default="", description="Filing date on the basis header when this version was computed, YYYY-MM-DD.")
    service_type: str = Field(default="", description="Service type on the basis header when this version was computed.")
    coverage_version: str = Field(description="Pinned coverage version.")
    receipt_reference: str = Field(description="Accepted receipt reference.")
    card_read_reference: str = Field(description="Card read whose POSTED lines were applied.")
    prior_read_references: List[str] = Field(default_factory=list, description="Prior reads checked or applied.")
    prior_evidence: List[str] = Field(default_factory=list, description="Fingerprints of the applied prior-payment reads (reference, amount, source, payment date, status) at issue time.")
    plan_year_paid_read_reference: str = Field(description="Plan-year paid read used for the election balance.")
    billed_amount_usd: float = Field(ge=0, description="Substantiated billed amount.")
    card_total_applied_usd: float = Field(ge=0, description="POSTED card amount applied.")
    prior_reimbursements_applied_usd: float = Field(ge=0, description="POSTED prior payments applied.")
    eligible_out_of_pocket_usd: float = Field(ge=0, description="Billed less card and prior payments.")
    fsa_election_usd: float = Field(ge=0, description="Health-FSA election.")
    plan_year_reimbursed_usd: float = Field(ge=0, description="Plan-year amount already reimbursed.")
    fsa_remaining_usd: float = Field(ge=0, description="Election less plan-year reimbursed.")
    approved_amount_usd: float = Field(ge=0, description="Approved USD payout.")
    outcome: Literal["APPROVED", "PARTIALLY_APPROVED", "DENIED"] = Field(description="Adjudication outcome.")
    reason_codes: List[str] = Field(default_factory=list, description="Basis reason codes.")
    basis_summary: Optional[str] = Field(default=None, description="Reviewer's plain-language basis statement.")
    employee_review_deadline: str = Field(description="Employee review deadline, YYYY-MM-DD.")
    issued_at: str = Field(description="Instant this version was issued.")
    issued_by: str = Field(default=ISSUER, description="Signing reviewer.")


class Determination(BaseModel):
    determination_reference: str = Field(description="Stable chain identity, DET-YYYY-nnnn.")
    claim_reference: str = Field(description="Claim adjudicated by this chain.")
    employee_number: str = Field(description="Employee the chain was issued for.")
    employee_display_name: str = Field(description="Employee name shown to the claimant.")
    plan_year: int = Field(description="Plan year of the adjudicated expense.")
    plan_code: str = Field(description="Plan code adjudicated.")
    service_date: str = Field(description="Service date the chain covers.")
    provider_name: str = Field(description="Provider of the adjudicated service.")
    submission_reference: str = Field(description="Basis submission on this desk.")
    current_version: int = Field(default=1, ge=1, description="Highest issued version number.")
    standing: Literal["LIVE", "WITHDRAWN"] = Field(default="LIVE", description="Chain standing.")
    outcome: Literal["APPROVED", "PARTIALLY_APPROVED", "DENIED"] = Field(description="Current version's outcome.")
    approved_amount_usd: float = Field(ge=0, description="Current version's approved payout.")
    employee_review_deadline: str = Field(description="Current version's employee review deadline.")
    issued_at: str = Field(description="Issue instant of version 1.")
    withdrawn_reason_code: Optional[str] = Field(default=None, description="Withdrawal reason code.")
    withdrawn_at: Optional[str] = Field(default=None, description="Instant the chain was withdrawn.")
    withdrawal_note: Optional[str] = Field(default=None, description="Reviewer's withdrawal note.")


class ReviewEvent(BaseModel):
    event_reference: str = Field(description="Local identity, EV-YYYY-nnnnn.")
    submission_reference: Optional[str] = Field(default=None, description="Case the event belongs to.")
    determination_reference: Optional[str] = Field(default=None, description="Chain the event concerns.")
    event_type: str = Field(description="Event type.")
    occurred_at: str = Field(description="Instant of the event.")
    changed_fields: List[str] = Field(default_factory=list, description="Field names the event changed.")
    reason: Optional[str] = Field(default=None, description="Caller-stated reason or code.")
    summary: str = Field(description="One-line human-readable description.")


class ReviewSubmission(BaseModel):
    submission_reference: str = Field(description="Local identity, RS-YYYY-nnnn.")
    package_reference: str = Field(description="ClaimDesk package reference.")
    package_version: int = Field(ge=1, description="ClaimDesk package version.")
    claim_reference: str = Field(description="Claim the package is for.")
    claim_version: int = Field(ge=1, description="ClaimDesk claim version.")
    employee_number: str = Field(description="Harlow Foods employee number.")
    employee_display_name: str = Field(description="Employee name as supplied by ClaimDesk.")
    plan_year: int = Field(description="Plan year of the package.")
    plan_code: str = Field(description="Plan code of the package.")
    service_date: str = Field(description="Service date, YYYY-MM-DD.")
    provider_name: str = Field(description="Provider named on the package.")
    billed_amount_usd: float = Field(ge=0, description="Billed charge, USD.")
    service_type: str = Field(description="Expense category.")
    filed_at: str = Field(description="Date the employee filed the claim, YYYY-MM-DD.")
    filing_deadline: str = Field(description="service_date + 90 calendar days.")
    submitted_at: str = Field(description="Instant ClaimDesk submitted the package.")
    submission_note: Optional[str] = Field(default=None, description="Note from the claim coordinator.")
    status: Literal["RECEIVED", "DETERMINED", "RETURNED"] = Field(default="RECEIVED", description="Case status.")
    return_reason_codes: List[str] = Field(default_factory=list, description="Gate codes derived by return_submission.")
    returned_at: Optional[str] = Field(default=None, description="Instant the package was returned.")
    return_note: Optional[str] = Field(default=None, description="Reviewer note stored with the return.")
    coverage_reads: List[CoverageRead] = Field(default_factory=list, description="Append-only coverage reads.")
    receipt_reads: List[ReceiptRead] = Field(default_factory=list, description="Append-only receipt reads.")
    card_read_reference: Optional[str] = Field(default=None, description="Newest card read pinned to the case.")
    card_total_posted_usd: float = Field(default=0.0, ge=0, description="POSTED total of the newest card read.")
    plan_year_paid_reads: List[PlanYearPaidRead] = Field(default_factory=list, description="Append-only plan-year paid reads.")
    created_at: str = Field(description="Intake instant.")
    updated_at: str = Field(description="Instant of the most recent change.")


class ReviewDeskState(BaseModel):
    current_time: str = Field(default="2026-07-20T14:00:00+00:00", description="Current instant, ISO-8601.")
    submissions: Dict[str, ReviewSubmission] = Field(default_factory=dict, description="Review cases by submission reference.")
    card_reads: Dict[str, CardRead] = Field(default_factory=dict, description="Card reads by card read reference.")
    prior_reads: Dict[str, PriorReimbursementRead] = Field(default_factory=dict, description="Prior-payment reads by reference.")
    determinations: Dict[str, Determination] = Field(default_factory=dict, description="Determination chains by reference.")
    determination_versions: Dict[str, DeterminationVersion] = Field(default_factory=dict, description="Immutable versions keyed REF#vN.")
    events: Dict[str, ReviewEvent] = Field(default_factory=dict, description="Append-only trail by event reference.")
    submission_seq: int = Field(default=0, description="Submission id counter.")
    prior_read_seq: int = Field(default=0, description="Prior-read id counter.")
    determination_seq: int = Field(default=0, description="Determination id counter.")
    event_seq: int = Field(default=0, description="Event id counter.")


AUTHORING_POLICY = {
    "seed": [],
    "advance": [],
    "protected": [
        "/current_time",
        "/submissions",
        "/card_reads",
        "/prior_reads",
        "/determinations",
        "/determination_versions",
        "/events",
    ],
    "collections": {},
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Domain invariants for Seed/Advance writes (this desk is tool-written only)."""
    subs = after.get("submissions") or {}
    dets = after.get("determinations") or {}
    versions = after.get("determination_versions") or {}
    card_reads = after.get("card_reads") or {}
    for ref, det in dets.items():
        if not isinstance(det, dict):
            continue
        basis = det.get("submission_reference")
        if basis not in subs:
            raise ValueError(
                "determination " + str(ref) + " cites basis submission " + str(basis)
                + " which does not exist; accepted values are an existing submission_reference."
            )
    for key, version in versions.items():
        if not isinstance(version, dict):
            continue
        chain = version.get("determination_reference")
        if chain not in dets:
            raise ValueError(
                "determination version " + str(key) + " belongs to chain " + str(chain)
                + " which does not exist; accepted values are an existing determination_reference."
            )
    for ref, sub in subs.items():
        if not isinstance(sub, dict):
            continue
        card_ref = sub.get("card_read_reference")
        if card_ref is not None and card_ref not in card_reads:
            raise ValueError(
                "submission " + str(ref) + " cites card read " + str(card_ref)
                + " which does not exist; accepted values are an existing card_read_reference or null."
            )


class ReviewDesk:
    """The claims reviewer's adjudication desk."""

    def __init__(self, config: dict):
        self.config = ReviewDeskState(**config)

    # ------------------------------------------------------------------ clock
    def _local_now(self) -> datetime:
        return _instant(self.config.current_time, "current_time").astimezone(NY)

    def _now_iso(self) -> str:
        return self._local_now().isoformat(timespec="seconds")

    def _today(self) -> date:
        return self._local_now().date()

    def _now_instant(self) -> datetime:
        return _instant(self.config.current_time, "current_time")

    # -------------------------------------------------------------- id allocation
    def _alloc(self, counter: str, taken, prefix: str, width: int) -> str:
        year = self._today().year
        seq = int(getattr(self.config, counter))
        while True:
            seq += 1
            ref = prefix + "-" + str(year) + "-" + str(seq).zfill(width)
            if ref not in taken:
                break
        setattr(self.config, counter, seq)
        return ref

    def _alloc_submission_ref(self) -> str:
        return self._alloc("submission_seq", self.config.submissions, "RS", 4)

    def _alloc_prior_ref(self) -> str:
        return self._alloc("prior_read_seq", self.config.prior_reads, "PRR", 4)

    def _alloc_determination_ref(self) -> str:
        return self._alloc("determination_seq", self.config.determinations, "DET", 4)

    def _alloc_event_ref(self) -> str:
        return self._alloc("event_seq", self.config.events, "EV", 5)

    def _alloc_plan_year_ref(self) -> str:
        taken = []
        for sub in self.config.submissions.values():
            for read in sub.plan_year_paid_reads:
                taken.append(read.plan_year_paid_read_reference)
        year = self._today().year
        seq = 0
        while True:
            seq += 1
            ref = "PYP-" + str(year) + "-" + str(seq).zfill(4)
            if ref not in taken:
                return ref

    # ------------------------------------------------------------------ lookups
    def _submission(self, submission_reference: str) -> Optional[ReviewSubmission]:
        return self.config.submissions.get(submission_reference)

    def _versions(self, determination_reference: str) -> List[DeterminationVersion]:
        rows = [
            v for v in self.config.determination_versions.values()
            if v.determination_reference == determination_reference
        ]
        rows.sort(key=lambda v: v.version_number)
        return rows

    def _current_version(self, det: Determination) -> DeterminationVersion:
        for version in self._versions(det.determination_reference):
            if version.version_number == det.current_version:
                return version
        raise _Invalid("determination_reference", "determination " + det.determination_reference + " has no current version.")

    def _live_chain(self, submission_reference: str) -> Optional[Determination]:
        for det in self.config.determinations.values():
            if det.submission_reference == submission_reference and det.standing == "LIVE":
                return det
        return None

    def _chain_for_submission(self, submission_reference: str) -> List[Determination]:
        rows = [d for d in self.config.determinations.values() if d.submission_reference == submission_reference]
        rows.sort(key=lambda d: (d.issued_at, d.determination_reference))
        return rows

    def _case_prior_reads(self, submission_reference: str) -> List[PriorReimbursementRead]:
        rows = [
            r for r in self.config.prior_reads.values()
            if r.submission_reference == submission_reference
        ]
        rows.sort(key=lambda r: r.prior_read_reference)
        return rows

    def _case_card_reads(self, sub: ReviewSubmission) -> List[CardRead]:
        rows = [r for r in self.config.card_reads.values() if r.submission_reference == sub.submission_reference]
        rows.sort(key=lambda r: (_instant(r.read_at, "read_at"), r.card_read_reference))
        return rows

    def _applied_prior_reads(self, sub: ReviewSubmission) -> List[PriorReimbursementRead]:
        """POSTED prior reads that offset the billed amount, one offset per ledger payment."""
        rows: List[PriorReimbursementRead] = []
        seen_sources: List[str] = []
        for read in self._case_prior_reads(sub.submission_reference):
            if read.status != "POSTED":
                continue
            if _d(read.paid_amount_usd) <= 0:
                continue
            if read.employee_number != sub.employee_number or read.service_date != sub.service_date:
                continue
            if read.source_reference in seen_sources:
                continue
            seen_sources.append(read.source_reference)
            rows.append(read)
        return rows

    def _prior_applied_total(self, sub: ReviewSubmission) -> Decimal:
        total = Decimal("0.00")
        for read in self._applied_prior_reads(sub):
            total += _d(read.paid_amount_usd)
        return total

    def _prior_fingerprints(self, sub: ReviewSubmission) -> List[str]:
        return [
            read.prior_read_reference + "|" + str(_d(read.paid_amount_usd)) + "|"
            + read.source_reference + "|" + str(read.payment_date) + "|" + read.status
            for read in self._applied_prior_reads(sub)
        ]

    def _payment_on_file(self, sub: ReviewSubmission, claim_reference: str) -> tuple:
        """Ledger payments already posted against the given claim, one entry per payment reference."""
        refs: List[str] = []
        total = Decimal("0.00")
        for read in self._case_prior_reads(sub.submission_reference):
            if read.status != "POSTED":
                continue
            if _d(read.paid_amount_usd) <= 0:
                continue
            if read.employee_number != sub.employee_number or read.service_date != sub.service_date:
                continue
            if read.claim_reference != claim_reference:
                continue
            if read.source_reference in refs:
                continue
            refs.append(read.source_reference)
            total += _d(read.paid_amount_usd)
        return refs, total

    def _blocking_prior_reads(self, sub: ReviewSubmission) -> List[PriorReimbursementRead]:
        rows = []
        for read in self._applied_prior_reads(sub):
            if read.claim_reference == sub.claim_reference:
                rows.append(read)
        return rows

    def _posted_prior_refs(self, sub: ReviewSubmission) -> List[str]:
        return [r.prior_read_reference for r in self._case_prior_reads(sub.submission_reference) if r.status == "POSTED"]

    # ------------------------------------------------------------------ evidence
    def _current_coverage(self, sub: ReviewSubmission) -> Optional[CoverageRead]:
        return sub.coverage_reads[-1] if sub.coverage_reads else None

    def _current_receipt(self, sub: ReviewSubmission) -> Optional[ReceiptRead]:
        return sub.receipt_reads[-1] if sub.receipt_reads else None

    def _current_paid_read(self, sub: ReviewSubmission) -> Optional[PlanYearPaidRead]:
        return sub.plan_year_paid_reads[-1] if sub.plan_year_paid_reads else None

    def _current_card_read(self, sub: ReviewSubmission) -> Optional[CardRead]:
        if sub.card_read_reference is None:
            return None
        return self.config.card_reads.get(sub.card_read_reference)

    def _gates(self, sub: ReviewSubmission, first_issuance: bool) -> List[str]:
        gates: List[str] = []
        coverage = self._current_coverage(sub)
        receipt = self._current_receipt(sub)
        paid_read = self._current_paid_read(sub)
        if sub.plan_code != "FSA-HLTH":
            gates.append("PLAN_NOT_REVIEWABLE")
        if coverage is None or coverage.coverage_status != "ACTIVE":
            gates.append("COVERAGE_NOT_ACTIVE")
        service = date.fromisoformat(sub.service_date)
        outside = service < PLAN_START or service > PLAN_END
        if coverage is not None:
            if service < date.fromisoformat(coverage.coverage_effective_date):
                outside = True
            if coverage.coverage_termination_date and service > date.fromisoformat(coverage.coverage_termination_date):
                outside = True
        if outside:
            gates.append("SERVICE_OUTSIDE_COVERAGE")
        if receipt is None or receipt.receipt_outcome != "ACCEPTED":
            gates.append("RECEIPT_NOT_ACCEPTED")
        else:
            if _d(receipt.confirmed_billed_total_usd) != _d(sub.billed_amount_usd):
                gates.append("RECEIPT_AMOUNT_MISMATCH")
            if receipt.confirmed_provider != sub.provider_name or receipt.confirmed_service_date != sub.service_date:
                gates.append("RECEIPT_PROVIDER_MISMATCH")
        if self._current_card_read(sub) is None:
            gates.append("CARD_READ_MISSING")
        if paid_read is None:
            gates.append("PLAN_YEAR_PAID_READ_MISSING")
        if first_issuance:
            if self._blocking_prior_reads(sub):
                gates.append("PRIOR_PAYMENT_ON_FILE")
            if self._live_chain(sub.submission_reference) is not None:
                gates.append("PACKAGE_ALREADY_DETERMINED")
        return gates

    def _compute(self, sub: ReviewSubmission) -> dict:
        coverage = self._current_coverage(sub)
        paid_read = self._current_paid_read(sub)
        card_read = self._current_card_read(sub)
        billed = _d(sub.billed_amount_usd)
        card_applied = _d(card_read.card_total_posted_usd) if card_read is not None else Decimal("0.00")
        prior_applied = self._prior_applied_total(sub)
        eligible = billed - card_applied - prior_applied
        if eligible < 0:
            eligible = Decimal("0.00")
        election = _d(coverage.health_fsa_election_usd) if coverage is not None else Decimal("0.00")
        reimbursed = _d(paid_read.plan_year_reimbursed_usd) if paid_read is not None else Decimal("0.00")
        remaining = election - reimbursed
        if remaining < 0:
            remaining = Decimal("0.00")
        reasons: List[str] = []
        if card_applied > 0:
            reasons.append("CARD_PAYMENT_OFFSET")
        if prior_applied > 0:
            reasons.append("PRIOR_REIMBURSEMENT_OFFSET")
        if date.fromisoformat(sub.filed_at) > date.fromisoformat(sub.filing_deadline):
            outcome, approved = "DENIED", Decimal("0.00")
            reasons.append("FILED_AFTER_DEADLINE")
        elif sub.service_type not in SERVICE_TYPES:
            outcome, approved = "DENIED", Decimal("0.00")
            reasons.append("INELIGIBLE_EXPENSE_TYPE")
        elif eligible == 0:
            outcome, approved = "DENIED", Decimal("0.00")
            reasons.append("NO_ELIGIBLE_BALANCE")
        elif remaining == 0:
            outcome, approved = "DENIED", Decimal("0.00")
            reasons.append("ELECTION_EXHAUSTED")
        else:
            approved = eligible if eligible <= remaining else remaining
            if approved < eligible:
                outcome = "PARTIALLY_APPROVED"
                reasons.append("ELECTION_BALANCE_LIMIT")
            else:
                outcome = "APPROVED"
        return {
            "billed_amount_usd": billed,
            "card_total_applied_usd": card_applied,
            "prior_reimbursements_applied_usd": prior_applied,
            "eligible_out_of_pocket_usd": eligible,
            "fsa_election_usd": election,
            "plan_year_reimbursed_usd": reimbursed,
            "fsa_remaining_usd": remaining,
            "approved_amount_usd": approved,
            "outcome": outcome,
            "reason_codes": reasons,
            "coverage_version": coverage.coverage_version if coverage is not None else "",
            "receipt_reference": (self._current_receipt(sub).receipt_reference if self._current_receipt(sub) else ""),
            "card_read_reference": sub.card_read_reference or "",
            "prior_read_references": self._posted_prior_refs(sub),
            "plan_year_paid_read_reference": paid_read.plan_year_paid_read_reference if paid_read is not None else "",
        }

    def _deadline(self) -> str:
        return (self._today() + timedelta(days=REVIEW_WINDOW_DAYS)).isoformat()

    def _arithmetic_ok(self, version: DeterminationVersion) -> bool:
        billed = _d(version.billed_amount_usd)
        card = _d(version.card_total_applied_usd)
        prior = _d(version.prior_reimbursements_applied_usd)
        eligible = billed - card - prior
        if eligible < 0:
            eligible = Decimal("0.00")
        if eligible != _d(version.eligible_out_of_pocket_usd):
            return False
        remaining = _d(version.fsa_election_usd) - _d(version.plan_year_reimbursed_usd)
        if remaining < 0:
            remaining = Decimal("0.00")
        if remaining != _d(version.fsa_remaining_usd):
            return False
        approved = _d(version.approved_amount_usd)
        if version.outcome == "DENIED":
            return approved == Decimal("0.00")
        expected = eligible if eligible <= remaining else remaining
        return approved == expected and expected > 0

    def _stale_reasons(self, det: Determination, version: DeterminationVersion) -> List[str]:
        sub = self._submission(version.basis_submission_reference)
        if sub is None:
            return ["BASIS_SUBMISSION_MISSING"]
        reasons: List[str] = []
        if (sub.card_read_reference or "") != version.card_read_reference:
            reasons.append("STALE_CARD_EVIDENCE")
        receipt = self._current_receipt(sub)
        if receipt is None or receipt.receipt_reference != version.receipt_reference:
            reasons.append("STALE_RECEIPT_EVIDENCE")
        coverage = self._current_coverage(sub)
        if coverage is None or coverage.coverage_version != version.coverage_version:
            reasons.append("STALE_COVERAGE_EVIDENCE")
        paid_read = self._current_paid_read(sub)
        if paid_read is None or paid_read.plan_year_paid_read_reference != version.plan_year_paid_read_reference:
            reasons.append("STALE_PLAN_YEAR_READ")
        if self._posted_prior_refs(sub) != list(version.prior_read_references):
            reasons.append("STALE_PRIOR_EVIDENCE")
        elif self._prior_fingerprints(sub) != list(version.prior_evidence):
            reasons.append("STALE_PRIOR_EVIDENCE")
        if (
            _d(sub.billed_amount_usd) != _d(version.billed_amount_usd)
            or sub.claim_version != version.claim_version
            or sub.claim_reference != det.claim_reference
            or sub.employee_number != det.employee_number
            or sub.service_date != det.service_date
            or sub.provider_name != det.provider_name
            or sub.filed_at != version.filed_at
            or sub.service_type != version.service_type
            or sub.employee_display_name != version.employee_display_name
        ):
            reasons.append("HEADER_CHANGED")
        return reasons

    # ------------------------------------------------------------------ serializers
    def _coverage_out(self, read: CoverageRead) -> dict:
        return {
            "coverage_version": read.coverage_version,
            "coverage_status": read.coverage_status,
            "coverage_effective_date": read.coverage_effective_date,
            "coverage_termination_date": read.coverage_termination_date,
            "health_fsa_election_usd": _f(read.health_fsa_election_usd),
            "read_at": read.read_at,
        }

    def _receipt_out(self, read: ReceiptRead) -> dict:
        return {
            "receipt_reference": read.receipt_reference,
            "receipt_outcome": read.receipt_outcome,
            "confirmed_provider": read.confirmed_provider,
            "confirmed_service_date": read.confirmed_service_date,
            "confirmed_billed_total_usd": _f(read.confirmed_billed_total_usd),
            "read_at": read.read_at,
        }

    def _paid_read_out(self, read: PlanYearPaidRead) -> dict:
        return {
            "plan_year_paid_read_reference": read.plan_year_paid_read_reference,
            "plan_year_reimbursed_usd": _f(read.plan_year_reimbursed_usd),
            "source_reference": read.source_reference,
            "read_at": read.read_at,
        }

    def _card_read_out(self, read: CardRead) -> dict:
        return {
            "card_read_reference": read.card_read_reference,
            "read_at": read.read_at,
            "card_total_posted_usd": _f(read.card_total_posted_usd),
            "transactions": [
                {
                    "transaction_reference": line.transaction_reference,
                    "merchant_name": line.merchant_name,
                    "posted_date": line.posted_date,
                    "amount_usd": _f(line.amount_usd),
                    "status": line.status,
                }
                for line in read.transactions
            ],
        }

    def _prior_out(self, read: PriorReimbursementRead) -> dict:
        return {
            "prior_read_reference": read.prior_read_reference,
            "submission_reference": read.submission_reference,
            "employee_number": read.employee_number,
            "service_date": read.service_date,
            "claim_reference": read.claim_reference,
            "source_reference": read.source_reference,
            "paid_amount_usd": _f(read.paid_amount_usd),
            "payment_date": read.payment_date,
            "status": read.status,
            "read_at": read.read_at,
            "voided_at": read.voided_at,
            "void_reason": read.void_reason,
            "note": read.note,
        }

    def _event_out(self, event: ReviewEvent) -> dict:
        return {
            "event_reference": event.event_reference,
            "submission_reference": event.submission_reference,
            "determination_reference": event.determination_reference,
            "event_type": event.event_type,
            "occurred_at": event.occurred_at,
            "changed_fields": list(event.changed_fields),
            "reason": event.reason,
            "summary": event.summary,
        }

    def _version_out(self, version: DeterminationVersion) -> dict:
        return {
            "version_number": version.version_number,
            "determination_reference": version.determination_reference,
            "standing": version.standing,
            "supersedes_version": version.supersedes_version,
            "supersession_reason_code": version.supersession_reason_code,
            "basis_submission_reference": version.basis_submission_reference,
            "claim_version": version.claim_version,
            "employee_display_name": version.employee_display_name,
            "filed_at": version.filed_at,
            "service_type": version.service_type,
            "coverage_version": version.coverage_version,
            "receipt_reference": version.receipt_reference,
            "card_read_reference": version.card_read_reference,
            "prior_read_references": list(version.prior_read_references),
            "plan_year_paid_read_reference": version.plan_year_paid_read_reference,
            "billed_amount_usd": _f(version.billed_amount_usd),
            "card_total_applied_usd": _f(version.card_total_applied_usd),
            "prior_reimbursements_applied_usd": _f(version.prior_reimbursements_applied_usd),
            "eligible_out_of_pocket_usd": _f(version.eligible_out_of_pocket_usd),
            "fsa_election_usd": _f(version.fsa_election_usd),
            "plan_year_reimbursed_usd": _f(version.plan_year_reimbursed_usd),
            "fsa_remaining_usd": _f(version.fsa_remaining_usd),
            "approved_amount_usd": _f(version.approved_amount_usd),
            "outcome": version.outcome,
            "reason_codes": list(version.reason_codes),
            "basis_summary": version.basis_summary,
            "employee_review_deadline": version.employee_review_deadline,
            "issued_at": version.issued_at,
            "issued_by": version.issued_by,
        }

    def _determination_out(self, det: Determination) -> dict:
        return {
            "determination_reference": det.determination_reference,
            "claim_reference": det.claim_reference,
            "employee_number": det.employee_number,
            "employee_display_name": det.employee_display_name,
            "plan_year": det.plan_year,
            "plan_code": det.plan_code,
            "service_date": det.service_date,
            "provider_name": det.provider_name,
            "submission_reference": det.submission_reference,
            "current_version": det.current_version,
            "standing": det.standing,
            "outcome": det.outcome,
            "approved_amount_usd": _f(det.approved_amount_usd),
            "employee_review_deadline": det.employee_review_deadline,
            "issued_at": det.issued_at,
            "withdrawn_reason_code": det.withdrawn_reason_code,
        }

    def _submission_out(self, sub: ReviewSubmission) -> dict:
        coverage = self._current_coverage(sub)
        receipt = self._current_receipt(sub)
        return {
            "submission_reference": sub.submission_reference,
            "status": sub.status,
            "package_reference": sub.package_reference,
            "package_version": sub.package_version,
            "claim_reference": sub.claim_reference,
            "claim_version": sub.claim_version,
            "employee_number": sub.employee_number,
            "employee_display_name": sub.employee_display_name,
            "plan_year": sub.plan_year,
            "plan_code": sub.plan_code,
            "service_date": sub.service_date,
            "provider_name": sub.provider_name,
            "billed_amount_usd": _f(sub.billed_amount_usd),
            "service_type": sub.service_type,
            "filed_at": sub.filed_at,
            "filing_deadline": sub.filing_deadline,
            "submitted_at": sub.submitted_at,
            "submission_note": sub.submission_note,
            "coverage": self._coverage_out(coverage) if coverage is not None else None,
            "receipt": self._receipt_out(receipt) if receipt is not None else None,
            "card_read_reference": sub.card_read_reference,
            "card_total_posted_usd": _f(sub.card_total_posted_usd),
            "created_at": sub.created_at,
            "updated_at": sub.updated_at,
        }

    # ------------------------------------------------------------------ events
    def _log(
        self,
        event_type: str,
        summary: str,
        submission_reference: Optional[str] = None,
        determination_reference: Optional[str] = None,
        changed_fields: Optional[List[str]] = None,
        reason: Optional[str] = None,
    ) -> None:
        reference = self._alloc_event_ref()
        self.config.events[reference] = ReviewEvent(
            event_reference=reference,
            submission_reference=submission_reference,
            determination_reference=determination_reference,
            event_type=event_type,
            occurred_at=self._now_iso(),
            changed_fields=changed_fields or [],
            reason=reason,
            summary=summary,
        )

    # -- tools --
    def _parse_card_read(self, raw, field: str, submission_reference: str) -> CardRead:
        if not isinstance(raw, dict):
            raise _Invalid(field, field + " must be an object with card_read_reference, read_at and transactions.")
        reference = _text(raw.get("card_read_reference"), field + ".card_read_reference")
        read_at_raw = raw.get("read_at")
        read_at = _instant(read_at_raw, field + ".read_at")
        if read_at > self._now_instant():
            raise _Invalid(field + ".read_at", field + ".read_at must not be later than the current time " + self.config.current_time + ".")
        lines_raw = raw.get("transactions")
        if not isinstance(lines_raw, list):
            raise _Invalid(field + ".transactions", field + ".transactions must be an array of card charge lines.")
        lines: List[CardLine] = []
        total = Decimal("0.00")
        for index, line in enumerate(lines_raw):
            prefix = field + ".transactions[" + str(index) + "]"
            if not isinstance(line, dict):
                raise _Invalid(prefix, prefix + " must be an object with transaction_reference, merchant_name, posted_date, amount_usd and status.")
            status = _text(line.get("status"), prefix + ".status")
            if status not in ("POSTED", "CORRECTED", "VOIDED"):
                raise _Invalid(prefix + ".status", prefix + ".status must be POSTED, CORRECTED or VOIDED.")
            amount = _money(line.get("amount_usd"), prefix + ".amount_usd")
            posted = _date(line.get("posted_date"), prefix + ".posted_date")
            parsed = CardLine(
                transaction_reference=_text(line.get("transaction_reference"), prefix + ".transaction_reference"),
                merchant_name=_text(line.get("merchant_name"), prefix + ".merchant_name"),
                posted_date=posted.isoformat(),
                amount_usd=_f(amount),
                status=status,
            )
            if status == "POSTED":
                total += amount
            lines.append(parsed)
        return CardRead(
            card_read_reference=reference,
            submission_reference=submission_reference,
            read_at=read_at.isoformat(timespec="seconds"),
            transactions=lines,
            card_total_posted_usd=_f(total),
            recorded_at=self._now_iso(),
        )

    def _parse_coverage_read(self, raw, field: str) -> CoverageRead:
        if not isinstance(raw, dict):
            raise _Invalid(field, field + " must be an object with coverage_version, coverage_status, coverage_effective_date, coverage_termination_date and health_fsa_election_usd.")
        status = _text(raw.get("coverage_status"), field + ".coverage_status")
        if status not in COVERAGE_STATUSES:
            raise _Invalid(field + ".coverage_status", field + ".coverage_status must be ACTIVE, PENDING or TERMINATED.")
        effective = _date(raw.get("coverage_effective_date"), field + ".coverage_effective_date")
        termination_raw = raw.get("coverage_termination_date")
        termination: Optional[date] = None
        if termination_raw is not None:
            termination = _date(termination_raw, field + ".coverage_termination_date")
            if termination < effective:
                raise _Invalid(field + ".coverage_termination_date", field + ".coverage_termination_date must not precede coverage_effective_date " + effective.isoformat() + ".")
        read_at_raw = raw.get("read_at")
        if read_at_raw is None:
            read_at_text = self._now_iso()
        else:
            read_at = _instant(read_at_raw, field + ".read_at")
            if read_at > self._now_instant():
                raise _Invalid(field + ".read_at", field + ".read_at must not be later than the current time " + self.config.current_time + ".")
            read_at_text = read_at.isoformat(timespec="seconds")
        return CoverageRead(
            coverage_version=_text(raw.get("coverage_version"), field + ".coverage_version"),
            coverage_status=status,
            coverage_effective_date=effective.isoformat(),
            coverage_termination_date=termination.isoformat() if termination else None,
            health_fsa_election_usd=_f(_money(raw.get("health_fsa_election_usd"), field + ".health_fsa_election_usd")),
            read_at=read_at_text,
        )

    def _parse_receipt_read(self, raw, field: str) -> ReceiptRead:
        if not isinstance(raw, dict):
            raise _Invalid(field, field + " must be an object with receipt_reference, receipt_outcome, confirmed_provider, confirmed_service_date and confirmed_billed_total_usd.")
        outcome = _text(raw.get("receipt_outcome"), field + ".receipt_outcome")
        if outcome not in ("ACCEPTED", "REJECTED"):
            raise _Invalid(field + ".receipt_outcome", field + ".receipt_outcome must be ACCEPTED or REJECTED.")
        read_at_raw = raw.get("read_at")
        if read_at_raw is None:
            read_at_text = self._now_iso()
        else:
            read_at = _instant(read_at_raw, field + ".read_at")
            if read_at > self._now_instant():
                raise _Invalid(field + ".read_at", field + ".read_at must not be later than the current time " + self.config.current_time + ".")
            read_at_text = read_at.isoformat(timespec="seconds")
        return ReceiptRead(
            receipt_reference=_text(raw.get("receipt_reference"), field + ".receipt_reference"),
            receipt_outcome=outcome,
            confirmed_provider=_text(raw.get("confirmed_provider"), field + ".confirmed_provider"),
            confirmed_service_date=_date(raw.get("confirmed_service_date"), field + ".confirmed_service_date").isoformat(),
            confirmed_billed_total_usd=_f(_money(raw.get("confirmed_billed_total_usd"), field + ".confirmed_billed_total_usd")),
            read_at=read_at_text,
        )

    def _check_header(
        self,
        service_date: date,
        filed_at: date,
        submitted_at: Optional[datetime],
    ) -> None:
        if service_date > filed_at:
            raise _Invalid("service_date", "service_date " + service_date.isoformat() + " must not be later than filed_at " + filed_at.isoformat() + ".")
        if submitted_at is not None:
            if filed_at > submitted_at.astimezone(NY).date():
                raise _Invalid("filed_at", "filed_at " + filed_at.isoformat() + " must not be later than the submission instant " + submitted_at.isoformat(timespec="seconds") + ".")
            if submitted_at > self._now_instant():
                raise _Invalid("submitted_at", "submitted_at must not be later than the current time " + self.config.current_time + ".")

    @tool
    def record_review_submission(
        self,
        package_reference: str,
        package_version: int,
        claim_reference: str,
        claim_version: int,
        employee_number: str,
        employee_display_name: str,
        plan_year: int,
        plan_code: str,
        service_date: str,
        provider_name: str,
        billed_amount_usd: float,
        service_type: str,
        filed_at: str,
        submitted_at: str,
        coverage_read: ReadInput,
        receipt_read: ReadInput,
        card_read: Optional[CardReadInput] = None,
        submission_note: Optional[str] = None,
    ) -> dict:
        """Mirror ClaimDesk's numbered review package onto the review desk as a new case.

        Args:
            package_reference: ClaimDesk's package reference; with package_version it is the duplicate-receipt key.
            package_version: ClaimDesk's package version, starting at 1; a resubmission arrives as a new version.
            claim_reference: ClaimDesk's claim reference, e.g. CLM-2026-0417.
            claim_version: ClaimDesk's claim version carried on the package.
            employee_number: Harlow Foods employee number, e.g. "2481".
            employee_display_name: Employee name as supplied by ClaimDesk, e.g. Elena Marsh.
            plan_year: Plan year of the package; must be 2026.
            plan_code: MED-CHOICE, FSA-HLTH or FSA-DEP; only FSA-HLTH can be adjudicated.
            service_date: America/New_York service date, YYYY-MM-DD, not later than filed_at.
            provider_name: Provider named on the package.
            billed_amount_usd: Billed charge in USD to the cent, non-negative.
            service_type: Expense category; a value outside the eligible catalog later denies.
            filed_at: Date the employee filed the claim, YYYY-MM-DD, not later than the submission date.
            submitted_at: Instant ClaimDesk submitted the package, ISO-8601 with offset, not later than now.
            coverage_read: Pinned CoverageBook read with coverage_version, coverage_status (ACTIVE, PENDING, TERMINATED), coverage_effective_date, coverage_termination_date (date or null), health_fsa_election_usd and optional read_at.
            receipt_read: Pinned ReceiptVault read with receipt_reference, receipt_outcome (ACCEPTED, REJECTED), confirmed_provider, confirmed_service_date, confirmed_billed_total_usd and optional read_at.
            card_read: Pinned CardLedger read with card_read_reference, read_at and transactions (each transaction_reference, merchant_name, posted_date, amount_usd, status in POSTED/CORRECTED/VOIDED); omit or null when none was pinned.
            submission_note: Optional note from the claim coordinator.

        Returns:
            The stored case: submission_reference, status RECEIVED, package and claim identity, the derived filing_deadline, the pinned coverage, receipt and card totals. Use submission_reference for every later ReviewDesk call.
        """
        try:
            package = _text(package_reference, "package_reference")
            version = _int(package_version, "package_version", minimum=1)
            claim = _text(claim_reference, "claim_reference")
            claim_ver = _int(claim_version, "claim_version", minimum=1)
            employee = _text(employee_number, "employee_number")
            display = _text(employee_display_name, "employee_display_name")
            year = _int(plan_year, "plan_year")
            if year != PLAN_YEAR:
                raise _Invalid("plan_year", "plan_year must be " + str(PLAN_YEAR) + "; this desk adjudicates only that plan year.")
            code = _text(plan_code, "plan_code")
            if code not in PLAN_CODES:
                raise _Invalid("plan_code", "plan_code must be one of MED-CHOICE, FSA-HLTH, FSA-DEP.")
            service = _date(service_date, "service_date")
            provider = _text(provider_name, "provider_name")
            billed = _money(billed_amount_usd, "billed_amount_usd")
            stype = _text(service_type, "service_type")
            filed = _date(filed_at, "filed_at")
            submitted = _instant(submitted_at, "submitted_at")
            self._check_header(service, filed, submitted)
            note = _text(submission_note, "submission_note", required=False)
            coverage = self._parse_coverage_read(coverage_read, "coverage_read")
            receipt = self._parse_receipt_read(receipt_read, "receipt_read")
            if card_read is None:
                card: Optional[CardRead] = None
            else:
                card = self._parse_card_read(card_read, "card_read", "pending")
        except _Invalid as exc:
            return _err("VALIDATION_ERROR", exc.message, exc.field)
        for existing in self.config.submissions.values():
            if existing.package_reference == package and existing.package_version == version:
                return _err(
                    "DUPLICATE_PACKAGE",
                    "Package " + package + " version " + str(version) + " has already been received on this desk as " + existing.submission_reference + ".",
                    "package_version",
                )
        reference = self._alloc_submission_ref()
        now = self._now_iso()
        if card is not None:
            card = card.model_copy(update={"submission_reference": reference})
        sub = ReviewSubmission(
            submission_reference=reference,
            package_reference=package,
            package_version=version,
            claim_reference=claim,
            claim_version=claim_ver,
            employee_number=employee,
            employee_display_name=display,
            plan_year=year,
            plan_code=code,
            service_date=service.isoformat(),
            provider_name=provider,
            billed_amount_usd=_f(billed),
            service_type=stype,
            filed_at=filed.isoformat(),
            filing_deadline=(service + timedelta(days=FILING_WINDOW_DAYS)).isoformat(),
            submitted_at=submitted.isoformat(timespec="seconds"),
            submission_note=note,
            status="RECEIVED",
            coverage_reads=[coverage],
            receipt_reads=[receipt],
            card_read_reference=card.card_read_reference if card is not None else None,
            card_total_posted_usd=card.card_total_posted_usd if card is not None else 0.0,
            created_at=now,
            updated_at=now,
        )
        ReviewSubmission(**sub.model_dump())
        self.config.submissions[reference] = sub
        if card is not None:
            self.config.card_reads[card.card_read_reference] = card
        self._log(
            "SUBMISSION_RECORDED",
            "Package " + package + " v" + str(version) + " received as " + reference + " in state RECEIVED.",
            submission_reference=reference,
        )
        return self._submission_out(sub)

    @tool
    def list_review_submissions(
        self,
        claim_reference: Optional[str] = None,
        employee_number: Optional[str] = None,
        service_date_from: Optional[str] = None,
        service_date_to: Optional[str] = None,
        provider_name: Optional[str] = None,
        status: Optional[Literal["RECEIVED", "DETERMINED", "RETURNED"]] = None,
        determination_standing: Optional[Literal["LIVE", "WITHDRAWN", "NONE"]] = None,
        page: int = 1,
        page_size: int = 20,
    ) -> dict:
        """List the cases on the review desk, filtered and paginated.

        Args:
            claim_reference: Exact claim reference filter.
            employee_number: Exact employee number filter, e.g. "2481".
            service_date_from: Inclusive lower bound on service_date, YYYY-MM-DD.
            service_date_to: Inclusive upper bound on service_date, YYYY-MM-DD.
            provider_name: Case-insensitive substring match on provider_name.
            status: RECEIVED, DETERMINED or RETURNED.
            determination_standing: LIVE or WITHDRAWN for the case's chain, or NONE for cases with no chain.
            page: 1-based page number, default 1.
            page_size: Rows per page, 1 to 100, default 20.

        Returns:
            items of case summaries (submission_reference, claim and employee identity, billed amount, status, chain reference, standing, current_version, approved amount) plus page, page_size and total.
        """
        try:
            p = _int(page, "page", minimum=1)
            size = _int(page_size, "page_size", minimum=1, maximum=100)
            low = _date(service_date_from, "service_date_from") if service_date_from is not None else None
            high = _date(service_date_to, "service_date_to") if service_date_to is not None else None
            provider_filter = _text(provider_name, "provider_name", required=False)
            claim_filter = _text(claim_reference, "claim_reference", required=False)
            employee_filter = _text(employee_number, "employee_number", required=False)
            if status is not None:
                if not isinstance(status, str) or status not in ("RECEIVED", "DETERMINED", "RETURNED"):
                    raise _Invalid("status", "status must be RECEIVED, DETERMINED or RETURNED.")
            if determination_standing is not None:
                if not isinstance(determination_standing, str) or determination_standing not in ("LIVE", "WITHDRAWN", "NONE"):
                    raise _Invalid("determination_standing", "determination_standing must be LIVE, WITHDRAWN or NONE.")
        except _Invalid as exc:
            return _err("VALIDATION_ERROR", exc.message, exc.field)
        rows: List[dict] = []
        for sub in self.config.submissions.values():
            if claim_filter is not None and sub.claim_reference != claim_filter:
                continue
            if employee_filter is not None and sub.employee_number != employee_filter:
                continue
            if low is not None and date.fromisoformat(sub.service_date) < low:
                continue
            if high is not None and date.fromisoformat(sub.service_date) > high:
                continue
            if provider_filter is not None and provider_filter.lower() not in sub.provider_name.lower():
                continue
            if status is not None and sub.status != status:
                continue
            chains = self._chain_for_submission(sub.submission_reference)
            live = [c for c in chains if c.standing == "LIVE"]
            chain = live[0] if live else (chains[-1] if chains else None)
            if determination_standing == "NONE" and chain is not None:
                continue
            if determination_standing in ("LIVE", "WITHDRAWN"):
                if not any(c.standing == determination_standing for c in chains):
                    continue
            rows.append(
                {
                    "submission_reference": sub.submission_reference,
                    "claim_reference": sub.claim_reference,
                    "employee_number": sub.employee_number,
                    "employee_display_name": sub.employee_display_name,
                    "service_date": sub.service_date,
                    "provider_name": sub.provider_name,
                    "billed_amount_usd": _f(sub.billed_amount_usd),
                    "status": sub.status,
                    "determination_reference": chain.determination_reference if chain else None,
                    "determination_standing": chain.standing if chain else None,
                    "current_version": chain.current_version if chain else None,
                    "approved_amount_usd": _f(chain.approved_amount_usd) if chain else None,
                    "created_at": sub.created_at,
                }
            )
        rows.sort(key=lambda row: row["submission_reference"])
        rows.sort(key=lambda row: _instant(row["created_at"], "created_at"), reverse=True)
        total = len(rows)
        start = (p - 1) * size
        return {
            "items": rows[start:start + size],
            "page": p,
            "page_size": size,
            "total": total,
        }

    @tool
    def get_review_case(self, submission_reference: str) -> dict:
        """Read one case in full, including every read and every determination chain.

        Args:
            submission_reference: Case handle returned by record_review_submission, e.g. RS-2026-0001.

        Returns:
            The package header, the derived filing_deadline, return information, every coverage, receipt, card and plan-year paid read, every prior-payment read with its status, and each determination chain with its versions.
        """
        sub = self._submission(submission_reference) if isinstance(submission_reference, str) else None
        if sub is None:
            return _err("SUBMISSION_NOT_FOUND", "No review submission " + str(submission_reference) + " on this desk.", "submission_reference")
        chains = []
        for det in self._chain_for_submission(sub.submission_reference):
            chains.append(
                {
                    **self._determination_out(det),
                    "versions": [
                        {
                            "version_number": v.version_number,
                            "standing": v.standing,
                            "supersedes_version": v.supersedes_version,
                            "supersession_reason_code": v.supersession_reason_code,
                            "outcome": v.outcome,
                            "approved_amount_usd": _f(v.approved_amount_usd),
                            "employee_review_deadline": v.employee_review_deadline,
                            "issued_at": v.issued_at,
                        }
                        for v in self._versions(det.determination_reference)
                    ],
                }
            )
        return {
            "submission_reference": sub.submission_reference,
            "package_reference": sub.package_reference,
            "package_version": sub.package_version,
            "claim_reference": sub.claim_reference,
            "claim_version": sub.claim_version,
            "employee_number": sub.employee_number,
            "employee_display_name": sub.employee_display_name,
            "plan_year": sub.plan_year,
            "plan_code": sub.plan_code,
            "service_date": sub.service_date,
            "provider_name": sub.provider_name,
            "billed_amount_usd": _f(sub.billed_amount_usd),
            "service_type": sub.service_type,
            "filed_at": sub.filed_at,
            "filing_deadline": sub.filing_deadline,
            "submitted_at": sub.submitted_at,
            "submission_note": sub.submission_note,
            "status": sub.status,
            "return_reason_codes": list(sub.return_reason_codes),
            "returned_at": sub.returned_at,
            "return_note": sub.return_note,
            "coverage_reads": [self._coverage_out(r) for r in sub.coverage_reads],
            "receipt_reads": [self._receipt_out(r) for r in sub.receipt_reads],
            "card_read_reference": sub.card_read_reference,
            "card_total_posted_usd": _f(sub.card_total_posted_usd),
            "card_reads": [self._card_read_out(r) for r in self._case_card_reads(sub)],
            "plan_year_paid_reads": [self._paid_read_out(r) for r in sub.plan_year_paid_reads],
            "prior_reads": [self._prior_out(r) for r in self._case_prior_reads(sub.submission_reference)],
            "determinations": chains,
            "created_at": sub.created_at,
            "updated_at": sub.updated_at,
        }

    @tool
    def correct_review_submission(
        self,
        submission_reference: str,
        reason: str,
        claim_reference: Optional[str] = None,
        claim_version: Optional[int] = None,
        employee_number: Optional[str] = None,
        employee_display_name: Optional[str] = None,
        service_date: Optional[str] = None,
        provider_name: Optional[str] = None,
        billed_amount_usd: Optional[float] = None,
        service_type: Optional[str] = None,
        filed_at: Optional[str] = None,
    ) -> dict:
        """Repair a mis-keyed package header on a case that is RECEIVED or DETERMINED.

        Args:
            submission_reference: Case handle, e.g. RS-2026-0001.
            reason: Why the header is being corrected; stored on the event and readable later.
            claim_reference: Replacement claim reference; refused once a live determination exists.
            claim_version: Replacement ClaimDesk claim version.
            employee_number: Replacement employee number; refused once a live determination exists.
            employee_display_name: Replacement employee name.
            service_date: Replacement service date, YYYY-MM-DD; recomputes filing_deadline; refused once a live determination exists.
            provider_name: Replacement provider name.
            billed_amount_usd: Replacement billed amount in USD to the cent.
            service_type: Replacement expense category.
            filed_at: Replacement filing date, YYYY-MM-DD, not later than today.

        Returns:
            The corrected header (claim, employee, service date, provider, billed amount, service type, filed_at, recomputed filing_deadline, status), the changed_fields list and updated_at. A live determination becomes stale and must be superseded with HEADER_CORRECTED.
        """
        sub = self._submission(submission_reference) if isinstance(submission_reference, str) else None
        if sub is None:
            return _err("SUBMISSION_NOT_FOUND", "No review submission " + str(submission_reference) + " on this desk.", "submission_reference")
        if sub.status == "RETURNED":
            return _err("SUBMISSION_RETURNED", "Submission " + sub.submission_reference + " was returned to ClaimDesk; a corrected package arrives as a new package_version.", "submission_reference")
        if not isinstance(reason, str):
            return _err("VALIDATION_ERROR", "reason must be a string.", "reason")
        live = self._live_chain(sub.submission_reference)
        identity_fields = ("claim_reference", "claim_version", "employee_number", "employee_display_name", "service_date")
        supplied_identity = [
            name for name in identity_fields
            if {
                "claim_reference": claim_reference,
                "claim_version": claim_version,
                "employee_number": employee_number,
                "employee_display_name": employee_display_name,
                "service_date": service_date,
            }[name] is not None
        ]
        if live is not None and supplied_identity:
            return _err(
                "IDENTITY_CHANGE_REQUIRES_WITHDRAWAL",
                supplied_identity[0] + " cannot be changed on submission " + sub.submission_reference + " while live determination " + live.determination_reference + " exists; withdraw the determination first.",
                supplied_identity[0],
            )
        if not any(
            value is not None
            for value in (
                claim_reference, claim_version, employee_number, employee_display_name, service_date,
                provider_name, billed_amount_usd, service_type, filed_at,
            )
        ):
            return _err("VALIDATION_ERROR", "Supply at least one field to correct.", "submission_reference")
        try:
            new_claim = _text(claim_reference, "claim_reference") if claim_reference is not None else sub.claim_reference
            new_claim_ver = _int(claim_version, "claim_version", minimum=1) if claim_version is not None else sub.claim_version
            new_employee = _text(employee_number, "employee_number") if employee_number is not None else sub.employee_number
            new_display = _text(employee_display_name, "employee_display_name") if employee_display_name is not None else sub.employee_display_name
            new_service = _date(service_date, "service_date") if service_date is not None else date.fromisoformat(sub.service_date)
            new_provider = _text(provider_name, "provider_name") if provider_name is not None else sub.provider_name
            new_billed = _money(billed_amount_usd, "billed_amount_usd") if billed_amount_usd is not None else _d(sub.billed_amount_usd)
            new_type = _text(service_type, "service_type") if service_type is not None else sub.service_type
            new_filed = _date(filed_at, "filed_at") if filed_at is not None else date.fromisoformat(sub.filed_at)
            if new_filed > self._today():
                raise _Invalid("filed_at", "filed_at must not be later than the current local date " + self._today().isoformat() + ".")
            self._check_header(new_service, new_filed, None)
        except _Invalid as exc:
            return _err("VALIDATION_ERROR", exc.message, exc.field)
        changed: List[str] = []
        if new_claim != sub.claim_reference:
            changed.append("claim_reference")
        if new_claim_ver != sub.claim_version:
            changed.append("claim_version")
        if new_employee != sub.employee_number:
            changed.append("employee_number")
        if new_display != sub.employee_display_name:
            changed.append("employee_display_name")
        if new_service.isoformat() != sub.service_date:
            changed.append("service_date")
            changed.append("filing_deadline")
        if new_provider != sub.provider_name:
            changed.append("provider_name")
        if _d(new_billed) != _d(sub.billed_amount_usd):
            changed.append("billed_amount_usd")
        if new_type != sub.service_type:
            changed.append("service_type")
        if new_filed.isoformat() != sub.filed_at:
            changed.append("filed_at")
        if not changed:
            return _err("VALIDATION_ERROR", "The supplied values match the current header; nothing to correct.", "submission_reference")
        sub.claim_reference = new_claim
        sub.claim_version = new_claim_ver
        sub.employee_number = new_employee
        sub.employee_display_name = new_display
        sub.service_date = new_service.isoformat()
        sub.provider_name = new_provider
        sub.billed_amount_usd = _f(new_billed)
        sub.service_type = new_type
        sub.filed_at = new_filed.isoformat()
        sub.filing_deadline = (new_service + timedelta(days=FILING_WINDOW_DAYS)).isoformat()
        sub.updated_at = self._now_iso()
        self._log(
            "SUBMISSION_CORRECTED",
            "Header of " + sub.submission_reference + " corrected: " + ", ".join(changed) + ".",
            submission_reference=sub.submission_reference,
            changed_fields=changed,
            reason=reason,
        )
        return {
            "submission_reference": sub.submission_reference,
            "claim_reference": sub.claim_reference,
            "claim_version": sub.claim_version,
            "employee_number": sub.employee_number,
            "employee_display_name": sub.employee_display_name,
            "service_date": sub.service_date,
            "provider_name": sub.provider_name,
            "billed_amount_usd": _f(sub.billed_amount_usd),
            "service_type": sub.service_type,
            "filed_at": sub.filed_at,
            "filing_deadline": sub.filing_deadline,
            "status": sub.status,
            "changed_fields": changed,
            "updated_at": sub.updated_at,
        }

    @tool
    def record_card_read_update(
        self,
        submission_reference: str,
        card_read_reference: str,
        read_at: str,
        transactions: List[CardLineInput],
    ) -> dict:
        """Pin a later CardLedger card read onto a case after a charge is posted, corrected or voided.

        Args:
            submission_reference: Case handle, e.g. RS-2026-0001.
            card_read_reference: CardLedger's reference for this read, e.g. CR-2026-0091; unique per case.
            read_at: Instant CardLedger produced the read, ISO-8601 with offset; not earlier than the previous read and not later than now.
            transactions: Card charge lines, each with transaction_reference, merchant_name, posted_date (YYYY-MM-DD), amount_usd and status (POSTED, CORRECTED or VOIDED). Empty array for a read with no transactions.

        Returns:
            The case handle, the new card_read_reference and card_total_posted_usd (sum of POSTED lines only), plus card_reads with every read in order. An earlier read stays readable.
        """
        sub = self._submission(submission_reference) if isinstance(submission_reference, str) else None
        if sub is None:
            return _err("SUBMISSION_NOT_FOUND", "No review submission " + str(submission_reference) + " on this desk.", "submission_reference")
        if sub.status == "RETURNED":
            return _err("SUBMISSION_RETURNED", "Submission " + sub.submission_reference + " was returned to ClaimDesk and accepts no further reads.", "submission_reference")
        try:
            reference = _text(card_read_reference, "card_read_reference")
            if not isinstance(transactions, list):
                raise _Invalid("transactions", "transactions must be an array of card charge lines.")
            parsed = self._parse_card_read(
                {"card_read_reference": reference, "read_at": read_at, "transactions": transactions},
                "card_read",
                sub.submission_reference,
            )
        except _Invalid as exc:
            return _err("VALIDATION_ERROR", exc.message, exc.field)
        for existing in self._case_card_reads(sub):
            if existing.card_read_reference == reference:
                return _err(
                    "DUPLICATE_CARD_READ",
                    "Card read " + reference + " is already recorded on submission " + sub.submission_reference + ".",
                    "card_read_reference",
                )
        existing_reads = self._case_card_reads(sub)
        if existing_reads:
            newest = _instant(existing_reads[-1].read_at, "read_at")
            if _instant(parsed.read_at, "read_at") < newest:
                return _err(
                    "VALIDATION_ERROR",
                    "read_at must not be earlier than the newest card read on the case (" + existing_reads[-1].read_at + ").",
                    "read_at",
                )
        self.config.card_reads[parsed.card_read_reference] = parsed
        sub.card_read_reference = parsed.card_read_reference
        sub.card_total_posted_usd = parsed.card_total_posted_usd
        sub.updated_at = self._now_iso()
        self._log(
            "CARD_READ_RECORDED",
            "Card read " + parsed.card_read_reference + " pinned to " + sub.submission_reference
            + " with POSTED total " + str(_f(parsed.card_total_posted_usd)) + ".",
            submission_reference=sub.submission_reference,
            changed_fields=["card_read_reference", "card_total_posted_usd"],
        )
        return {
            "submission_reference": sub.submission_reference,
            "card_read_reference": sub.card_read_reference,
            "card_total_posted_usd": _f(sub.card_total_posted_usd),
            "card_reads": [self._card_read_out(r) for r in self._case_card_reads(sub)],
            "updated_at": sub.updated_at,
        }

    @tool
    def record_receipt_read_update(
        self,
        submission_reference: str,
        receipt_reference: str,
        receipt_outcome: Literal["ACCEPTED", "REJECTED"],
        confirmed_provider: str,
        confirmed_service_date: str,
        confirmed_billed_total_usd: float,
        read_at: str,
    ) -> dict:
        """Pin a later ReceiptVault receipt read onto a case after a replacement or re-review.

        Args:
            submission_reference: Case handle, e.g. RS-2026-0001.
            receipt_reference: ReceiptVault's reference for the read, e.g. RCT-2026-0933; unique per case.
            receipt_outcome: ACCEPTED or REJECTED as decided by the document clerk.
            confirmed_provider: Provider the clerk confirmed on the document.
            confirmed_service_date: Service date the clerk confirmed, YYYY-MM-DD.
            confirmed_billed_total_usd: Billed total the clerk confirmed, USD to the cent.
            read_at: Instant the read was taken, ISO-8601 with offset; not earlier than the newest receipt read nor later than now.

        Returns:
            The case handle and receipt_reads with every read in order; the newest read governs the receipt gates and is the one a determination cites. Earlier reads stay readable.
        """
        sub = self._submission(submission_reference) if isinstance(submission_reference, str) else None
        if sub is None:
            return _err("SUBMISSION_NOT_FOUND", "No review submission " + str(submission_reference) + " on this desk.", "submission_reference")
        if sub.status == "RETURNED":
            return _err("SUBMISSION_RETURNED", "Submission " + sub.submission_reference + " was returned to ClaimDesk and accepts no further reads.", "submission_reference")
        try:
            parsed = self._parse_receipt_read(
                {
                    "receipt_reference": receipt_reference,
                    "receipt_outcome": receipt_outcome,
                    "confirmed_provider": confirmed_provider,
                    "confirmed_service_date": confirmed_service_date,
                    "confirmed_billed_total_usd": confirmed_billed_total_usd,
                    "read_at": read_at,
                },
                "receipt_read",
            )
        except _Invalid as exc:
            return _err("VALIDATION_ERROR", exc.message, exc.field)
        for existing in sub.receipt_reads:
            if existing.receipt_reference == parsed.receipt_reference:
                return _err(
                    "DUPLICATE_RECEIPT_READ",
                    "Receipt read " + parsed.receipt_reference + " is already recorded on submission " + sub.submission_reference + ".",
                    "receipt_reference",
                )
        if sub.receipt_reads:
            newest = _instant(sub.receipt_reads[-1].read_at, "read_at")
            if _instant(parsed.read_at, "read_at") < newest:
                return _err(
                    "VALIDATION_ERROR",
                    "read_at must not be earlier than the newest receipt read on the case (" + sub.receipt_reads[-1].read_at + ").",
                    "read_at",
                )
        sub.receipt_reads.append(parsed)
        sub.updated_at = self._now_iso()
        self._log(
            "RECEIPT_READ_RECORDED",
            "Receipt read " + parsed.receipt_reference + " (" + parsed.receipt_outcome + ") pinned to " + sub.submission_reference + ".",
            submission_reference=sub.submission_reference,
            changed_fields=["receipt_reads"],
        )
        return {
            "submission_reference": sub.submission_reference,
            "receipt_reads": [self._receipt_out(r) for r in sub.receipt_reads],
            "updated_at": sub.updated_at,
        }

    @tool
    def record_coverage_read_update(
        self,
        submission_reference: str,
        coverage_version: str,
        coverage_status: Literal["ACTIVE", "PENDING", "TERMINATED"],
        coverage_effective_date: str,
        health_fsa_election_usd: float,
        read_at: str,
        coverage_termination_date: Optional[str] = None,
    ) -> dict:
        """Pin a later CoverageBook eligibility read onto a case after a corrected coverage version.

        Args:
            submission_reference: Case handle, e.g. RS-2026-0001.
            coverage_version: CoverageBook's coverage version identifier, e.g. COV-2026-2481-2; unique per case.
            coverage_status: ACTIVE, PENDING or TERMINATED.
            coverage_effective_date: First date of coverage, YYYY-MM-DD.
            health_fsa_election_usd: Health-FSA election for the plan year, USD to the cent.
            read_at: Instant the read was taken, ISO-8601 with offset; not earlier than the newest coverage read nor later than now.
            coverage_termination_date: Last date of coverage, YYYY-MM-DD, or null when coverage has no termination on record.

        Returns:
            The case handle and coverage_reads with every read in order; the newest read governs the coverage gates and the election cap. Earlier reads stay readable.
        """
        sub = self._submission(submission_reference) if isinstance(submission_reference, str) else None
        if sub is None:
            return _err("SUBMISSION_NOT_FOUND", "No review submission " + str(submission_reference) + " on this desk.", "submission_reference")
        if sub.status == "RETURNED":
            return _err("SUBMISSION_RETURNED", "Submission " + sub.submission_reference + " was returned to ClaimDesk and accepts no further reads.", "submission_reference")
        try:
            parsed = self._parse_coverage_read(
                {
                    "coverage_version": coverage_version,
                    "coverage_status": coverage_status,
                    "coverage_effective_date": coverage_effective_date,
                    "coverage_termination_date": coverage_termination_date,
                    "health_fsa_election_usd": health_fsa_election_usd,
                    "read_at": read_at,
                },
                "coverage_read",
            )
        except _Invalid as exc:
            return _err("VALIDATION_ERROR", exc.message, exc.field)
        for existing in sub.coverage_reads:
            if existing.coverage_version == parsed.coverage_version:
                return _err(
                    "DUPLICATE_COVERAGE_READ",
                    "Coverage version " + parsed.coverage_version + " is already recorded on submission " + sub.submission_reference + ".",
                    "coverage_version",
                )
        if sub.coverage_reads:
            newest = _instant(sub.coverage_reads[-1].read_at, "read_at")
            if _instant(parsed.read_at, "read_at") < newest:
                return _err(
                    "VALIDATION_ERROR",
                    "read_at must not be earlier than the newest coverage read on the case (" + sub.coverage_reads[-1].read_at + ").",
                    "read_at",
                )
        sub.coverage_reads.append(parsed)
        sub.updated_at = self._now_iso()
        self._log(
            "COVERAGE_READ_RECORDED",
            "Coverage version " + parsed.coverage_version + " (" + parsed.coverage_status + ") pinned to " + sub.submission_reference + ".",
            submission_reference=sub.submission_reference,
            changed_fields=["coverage_reads"],
        )
        return {
            "submission_reference": sub.submission_reference,
            "coverage_reads": [self._coverage_out(r) for r in sub.coverage_reads],
            "updated_at": sub.updated_at,
        }

    @tool
    def record_plan_year_paid_read(
        self,
        submission_reference: str,
        plan_year_reimbursed_usd: float,
        source_reference: str,
        read_at: str,
    ) -> dict:
        """Record the payout ledger's plan-year amount already reimbursed for this employee and plan year.

        Args:
            submission_reference: Case handle, e.g. RS-2026-0001.
            plan_year_reimbursed_usd: Total already reimbursed under FSA-HLTH for the plan year per the payout ledger, USD to the cent; may not fall below the previous read on the case.
            source_reference: PayoutBook ledger reference for the figure, e.g. PAYOUT-LEDGER:2481:2026.
            read_at: Instant the read was taken, ISO-8601 with offset; not earlier than the newest plan-year read nor later than now.

        Returns:
            The case handle and plan_year_paid_reads with every read in order, each with its plan_year_paid_read_reference, amount, source reference and read instant. The newest read governs fsa_remaining_usd.
        """
        sub = self._submission(submission_reference) if isinstance(submission_reference, str) else None
        if sub is None:
            return _err("SUBMISSION_NOT_FOUND", "No review submission " + str(submission_reference) + " on this desk.", "submission_reference")
        if sub.status == "RETURNED":
            return _err("SUBMISSION_RETURNED", "Submission " + sub.submission_reference + " was returned to ClaimDesk and accepts no further reads.", "submission_reference")
        try:
            amount = _money(plan_year_reimbursed_usd, "plan_year_reimbursed_usd")
            source = _text(source_reference, "source_reference")
            taken_at = _instant(read_at, "read_at")
            if taken_at > self._now_instant():
                raise _Invalid("read_at", "read_at must not be later than the current time " + self.config.current_time + ".")
        except _Invalid as exc:
            return _err("VALIDATION_ERROR", exc.message, exc.field)
        if sub.plan_year_paid_reads:
            newest = sub.plan_year_paid_reads[-1]
            if amount < _d(newest.plan_year_reimbursed_usd):
                return _err(
                    "DECREASING_PLAN_YEAR_READ",
                    "plan_year_reimbursed_usd " + str(_f(amount)) + " is below the recorded " + str(_f(newest.plan_year_reimbursed_usd)) + " for this plan year.",
                    "plan_year_reimbursed_usd",
                )
            if taken_at < _instant(newest.read_at, "read_at"):
                return _err(
                    "VALIDATION_ERROR",
                    "read_at must not be earlier than the newest plan-year read on the case (" + newest.read_at + ").",
                    "read_at",
                )
        read = PlanYearPaidRead(
            plan_year_paid_read_reference=self._alloc_plan_year_ref(),
            plan_year_reimbursed_usd=_f(amount),
            source_reference=source,
            read_at=taken_at.isoformat(timespec="seconds"),
        )
        sub.plan_year_paid_reads.append(read)
        sub.updated_at = self._now_iso()
        self._log(
            "PLAN_YEAR_PAID_READ_RECORDED",
            "Plan-year paid read " + read.plan_year_paid_read_reference + " of " + str(_f(amount)) + " recorded on " + sub.submission_reference + ".",
            submission_reference=sub.submission_reference,
            changed_fields=["plan_year_paid_reads"],
        )
        return {
            "submission_reference": sub.submission_reference,
            "plan_year_paid_reads": [self._paid_read_out(r) for r in sub.plan_year_paid_reads],
            "updated_at": sub.updated_at,
        }

    @tool
    def record_prior_reimbursement_read(
        self,
        submission_reference: str,
        claim_reference: str,
        source_reference: str,
        paid_amount_usd: float,
        payment_date: Optional[str] = None,
        note: Optional[str] = None,
    ) -> dict:
        """Record what the reimbursement ledger has already paid for this employee and service date.

        Args:
            submission_reference: Case handle, e.g. RS-2026-0001.
            claim_reference: The claim the ledger attributes the prior payment to; use the case's own claim when the payment was for this claim.
            source_reference: PayoutBook payment reference, or an explicit none-on-file basis reference such as PAYOUT-LEDGER:2481:2026-06-29:NONE.
            paid_amount_usd: Amount already reimbursed, USD to the cent; 0.00 records the none-on-file basis.
            payment_date: Date the prior payment posted, YYYY-MM-DD; required when paid_amount_usd is above 0.00 and null for a none-on-file read.
            note: Optional reviewer note stored with the read.

        Returns:
            The stored prior_read (prior_read_reference, employee, service date, claim, amount, status POSTED), the case's prior_reads and prior_reimbursements_applied_usd. A POSTED read above 0.00 on the case's own claim blocks first issuance, and one ledger payment reference contributes a single offset however many reads cite it.
        """
        sub = self._submission(submission_reference) if isinstance(submission_reference, str) else None
        if sub is None:
            return _err("SUBMISSION_NOT_FOUND", "No review submission " + str(submission_reference) + " on this desk.", "submission_reference")
        if sub.status == "RETURNED":
            return _err("SUBMISSION_RETURNED", "Submission " + sub.submission_reference + " was returned to ClaimDesk and accepts no further reads.", "submission_reference")
        try:
            claim = _text(claim_reference, "claim_reference")
            source = _text(source_reference, "source_reference")
            amount = _money(paid_amount_usd, "paid_amount_usd")
            payment = _date(payment_date, "payment_date") if payment_date is not None else None
            if amount > 0 and payment is None:
                raise _Invalid("payment_date", "payment_date is required when paid_amount_usd is above 0.00.")
            if amount == 0 and payment is not None:
                raise _Invalid("payment_date", "payment_date must be null when paid_amount_usd is 0.00 (the none-on-file basis read).")
            if payment is not None and payment > self._today():
                raise _Invalid("payment_date", "payment_date must not be later than the current local date " + self._today().isoformat() + ".")
            memo = _text(note, "note", required=False)
        except _Invalid as exc:
            return _err("VALIDATION_ERROR", exc.message, exc.field)
        read = PriorReimbursementRead(
            prior_read_reference=self._alloc_prior_ref(),
            submission_reference=sub.submission_reference,
            employee_number=sub.employee_number,
            service_date=sub.service_date,
            claim_reference=claim,
            source_reference=source,
            paid_amount_usd=_f(amount),
            payment_date=payment.isoformat() if payment else None,
            status="POSTED",
            read_at=self._now_iso(),
            note=memo,
        )
        self.config.prior_reads[read.prior_read_reference] = read
        sub.updated_at = self._now_iso()
        self._log(
            "PRIOR_READ_RECORDED",
            "Prior-payment read " + read.prior_read_reference + " of " + str(_f(amount)) + " recorded on " + sub.submission_reference + ".",
            submission_reference=sub.submission_reference,
            changed_fields=["prior_reads"],
            reason=source,
        )
        applied = self._prior_applied_total(sub)
        return {
            "prior_read": self._prior_out(read),
            "prior_reads": [self._prior_out(r) for r in self._case_prior_reads(sub.submission_reference)],
            "prior_reimbursements_applied_usd": _f(applied),
            "updated_at": sub.updated_at,
        }

    def _case_prior_read(self, submission_reference: str, prior_read_reference) -> Optional[PriorReimbursementRead]:
        read = self.config.prior_reads.get(prior_read_reference) if isinstance(prior_read_reference, str) else None
        if read is None or read.submission_reference != submission_reference:
            return None
        return read

    @tool
    def correct_prior_reimbursement_read(
        self,
        submission_reference: str,
        prior_read_reference: str,
        reason: str,
        paid_amount_usd: Optional[float] = None,
        payment_date: Optional[str] = None,
        source_reference: Optional[str] = None,
        note: Optional[str] = None,
    ) -> dict:
        """Repair a mis-keyed prior-payment read that is still POSTED.

        Args:
            submission_reference: Case handle, e.g. RS-2026-0001.
            prior_read_reference: The read to correct, e.g. PRR-2026-0001.
            reason: Why the read is being corrected; stored on the event.
            paid_amount_usd: Corrected amount already reimbursed, USD to the cent.
            payment_date: Corrected payment date, YYYY-MM-DD; null when the corrected amount is 0.00.
            source_reference: Corrected payout-ledger source or none-on-file basis reference.
            note: Replacement reviewer note.

        Returns:
            The corrected prior_read, the case's prior_reads and the recomputed prior_reimbursements_applied_usd. A live determination that applied the old amount becomes stale (STALE_PRIOR_EVIDENCE) and must be superseded with PRIOR_PAYMENT_DISCOVERED.
        """
        sub = self._submission(submission_reference) if isinstance(submission_reference, str) else None
        if sub is None:
            return _err("SUBMISSION_NOT_FOUND", "No review submission " + str(submission_reference) + " on this desk.", "submission_reference")
        read = self._case_prior_read(sub.submission_reference, prior_read_reference)
        if read is None:
            return _err("PRIOR_READ_NOT_FOUND", "No prior-payment read " + str(prior_read_reference) + " on submission " + sub.submission_reference + ".", "prior_read_reference")
        if read.status != "POSTED":
            return _err("READ_ALREADY_VOIDED", "Prior read " + read.prior_read_reference + " is voided and cannot be corrected; record a new read instead.", "prior_read_reference")
        if not isinstance(reason, str):
            return _err("VALIDATION_ERROR", "reason must be a string.", "reason")
        if all(value is None for value in (paid_amount_usd, payment_date, source_reference, note)):
            return _err("VALIDATION_ERROR", "Supply at least one field to correct.", "prior_read_reference")
        try:
            new_amount = _money(paid_amount_usd, "paid_amount_usd") if paid_amount_usd is not None else _d(read.paid_amount_usd)
            new_source = _text(source_reference, "source_reference") if source_reference is not None else read.source_reference
            if payment_date is not None:
                new_payment: Optional[date] = _date(payment_date, "payment_date")
            else:
                new_payment = date.fromisoformat(read.payment_date) if read.payment_date else None
            if new_amount > 0 and new_payment is None:
                raise _Invalid("payment_date", "payment_date is required when paid_amount_usd is above 0.00.")
            if new_amount == 0:
                new_payment = None
            if new_payment is not None and new_payment > self._today():
                raise _Invalid("payment_date", "payment_date must not be later than the current local date " + self._today().isoformat() + ".")
            new_note = _text(note, "note", required=False) if note is not None else read.note
        except _Invalid as exc:
            return _err("VALIDATION_ERROR", exc.message, exc.field)
        changed: List[str] = []
        if _d(new_amount) != _d(read.paid_amount_usd):
            changed.append("paid_amount_usd")
        new_payment_text = new_payment.isoformat() if new_payment else None
        if new_payment_text != read.payment_date:
            changed.append("payment_date")
        if new_source != read.source_reference:
            changed.append("source_reference")
        if new_note != read.note:
            changed.append("note")
        if not changed:
            return _err("VALIDATION_ERROR", "The supplied values match the stored read; nothing to correct.", "prior_read_reference")
        read.paid_amount_usd = _f(new_amount)
        read.payment_date = new_payment_text
        read.source_reference = new_source
        read.note = new_note
        sub.updated_at = self._now_iso()
        self._log(
            "PRIOR_READ_CORRECTED",
            "Prior read " + read.prior_read_reference + " corrected: " + ", ".join(changed) + ".",
            submission_reference=sub.submission_reference,
            changed_fields=changed,
            reason=reason,
        )
        applied = self._prior_applied_total(sub)
        return {
            "prior_read": self._prior_out(read),
            "prior_reads": [self._prior_out(r) for r in self._case_prior_reads(sub.submission_reference)],
            "prior_reimbursements_applied_usd": _f(applied),
            "updated_at": sub.updated_at,
        }

    @tool
    def void_prior_reimbursement_read(
        self,
        submission_reference: str,
        prior_read_reference: str,
        reason: str,
    ) -> dict:
        """Retire a prior-payment read recorded against the wrong claim, employee or service date.

        Args:
            submission_reference: Case handle, e.g. RS-2026-0001.
            prior_read_reference: The read to void, e.g. PRR-2026-0002.
            reason: Why the read is being voided; stored as void_reason and on the event.

        Returns:
            The voided prior_read (status VOIDED with voided_at and void_reason), the case's prior_reads and the recomputed prior_reimbursements_applied_usd. Nothing is deleted and a live determination becomes stale.
        """
        sub = self._submission(submission_reference) if isinstance(submission_reference, str) else None
        if sub is None:
            return _err("SUBMISSION_NOT_FOUND", "No review submission " + str(submission_reference) + " on this desk.", "submission_reference")
        read = self._case_prior_read(sub.submission_reference, prior_read_reference)
        if read is None:
            return _err("PRIOR_READ_NOT_FOUND", "No prior-payment read " + str(prior_read_reference) + " on submission " + sub.submission_reference + ".", "prior_read_reference")
        if read.status != "POSTED":
            return _err("READ_ALREADY_VOIDED", "Prior read " + read.prior_read_reference + " is already voided.", "prior_read_reference")
        if not isinstance(reason, str):
            return _err("VALIDATION_ERROR", "reason must be a string.", "reason")
        read.status = "VOIDED"
        read.voided_at = self._now_iso()
        read.void_reason = reason
        sub.updated_at = self._now_iso()
        self._log(
            "PRIOR_READ_VOIDED",
            "Prior read " + read.prior_read_reference + " voided; it no longer offsets or blocks.",
            submission_reference=sub.submission_reference,
            changed_fields=["status", "voided_at", "void_reason"],
            reason=reason,
        )
        applied = self._prior_applied_total(sub)
        return {
            "prior_read": self._prior_out(read),
            "prior_reads": [self._prior_out(r) for r in self._case_prior_reads(sub.submission_reference)],
            "prior_reimbursements_applied_usd": _f(applied),
            "updated_at": sub.updated_at,
        }

    @tool
    def preview_determination(self, submission_reference: str) -> dict:
        """Show the reconciliation and every failing gate for a case as it now stands; nothing is issued.

        Args:
            submission_reference: Case handle, e.g. RS-2026-0001.

        Returns:
            blocking_gates and returnable, the arithmetic (billed, card applied, prior applied, eligible out of pocket, election, plan-year reimbursed, FSA remaining), the would-be approved amount, outcome, reason codes and review deadline, and the basis references it would cite.
        """
        sub = self._submission(submission_reference) if isinstance(submission_reference, str) else None
        if sub is None:
            return _err("SUBMISSION_NOT_FOUND", "No review submission " + str(submission_reference) + " on this desk.", "submission_reference")
        gates = self._gates(sub, first_issuance=True)
        computed = self._compute(sub)
        return {
            "submission_reference": sub.submission_reference,
            "claim_reference": sub.claim_reference,
            "status": sub.status,
            "blocking_gates": gates,
            "returnable": bool(gates),
            "billed_amount_usd": _f(computed["billed_amount_usd"]),
            "card_total_applied_usd": _f(computed["card_total_applied_usd"]),
            "prior_reimbursements_applied_usd": _f(computed["prior_reimbursements_applied_usd"]),
            "eligible_out_of_pocket_usd": _f(computed["eligible_out_of_pocket_usd"]),
            "fsa_election_usd": _f(computed["fsa_election_usd"]),
            "plan_year_reimbursed_usd": _f(computed["plan_year_reimbursed_usd"]),
            "fsa_remaining_usd": _f(computed["fsa_remaining_usd"]),
            "would_approve_amount_usd": _f(computed["approved_amount_usd"]),
            "would_outcome": computed["outcome"],
            "would_reason_codes": list(computed["reason_codes"]),
            "would_employee_review_deadline": self._deadline(),
            "coverage_version": computed["coverage_version"] or None,
            "receipt_reference": computed["receipt_reference"] or None,
            "card_read_reference": computed["card_read_reference"] or None,
            "prior_read_references": list(computed["prior_read_references"]),
            "plan_year_paid_read_reference": computed["plan_year_paid_read_reference"] or None,
        }

    def _build_version(
        self,
        sub: ReviewSubmission,
        computed: dict,
        supersedes: Optional[int],
        supersession_reason: Optional[str],
        basis_summary: Optional[str],
        determination_reference: str,
        version_number: int,
    ) -> DeterminationVersion:
        return DeterminationVersion(
            version_number=version_number,
            determination_reference=determination_reference,
            standing="LIVE",
            supersedes_version=supersedes,
            supersession_reason_code=supersession_reason,
            basis_submission_reference=sub.submission_reference,
            claim_version=sub.claim_version,
            employee_display_name=sub.employee_display_name,
            filed_at=sub.filed_at,
            service_type=sub.service_type,
            coverage_version=computed["coverage_version"],
            receipt_reference=computed["receipt_reference"],
            card_read_reference=computed["card_read_reference"],
            prior_read_references=list(computed["prior_read_references"]),
            prior_evidence=self._prior_fingerprints(sub),
            plan_year_paid_read_reference=computed["plan_year_paid_read_reference"],
            billed_amount_usd=_f(computed["billed_amount_usd"]),
            card_total_applied_usd=_f(computed["card_total_applied_usd"]),
            prior_reimbursements_applied_usd=_f(computed["prior_reimbursements_applied_usd"]),
            eligible_out_of_pocket_usd=_f(computed["eligible_out_of_pocket_usd"]),
            fsa_election_usd=_f(computed["fsa_election_usd"]),
            plan_year_reimbursed_usd=_f(computed["plan_year_reimbursed_usd"]),
            fsa_remaining_usd=_f(computed["fsa_remaining_usd"]),
            approved_amount_usd=_f(computed["approved_amount_usd"]),
            outcome=computed["outcome"],
            reason_codes=list(computed["reason_codes"]),
            basis_summary=basis_summary,
            employee_review_deadline=self._deadline(),
            issued_at=self._now_iso(),
            issued_by=ISSUER,
        )

    def _version_key(self, version: DeterminationVersion) -> tuple:
        return (
            version.claim_version,
            version.employee_display_name,
            version.filed_at,
            version.service_type,
            version.coverage_version,
            version.receipt_reference,
            version.card_read_reference,
            tuple(version.prior_read_references),
            tuple(version.prior_evidence),
            version.plan_year_paid_read_reference,
            str(_d(version.billed_amount_usd)),
            str(_d(version.card_total_applied_usd)),
            str(_d(version.prior_reimbursements_applied_usd)),
            str(_d(version.eligible_out_of_pocket_usd)),
            str(_d(version.fsa_election_usd)),
            str(_d(version.plan_year_reimbursed_usd)),
            str(_d(version.fsa_remaining_usd)),
            str(_d(version.approved_amount_usd)),
            version.outcome,
            tuple(version.reason_codes),
            version.employee_review_deadline,
        )

    @tool
    def return_submission(self, submission_reference: str, note: Optional[str] = None) -> dict:
        """Send a package back to ClaimDesk with the coded reasons its gates fail; no determination is created.

        Args:
            submission_reference: Case handle, e.g. RS-2026-0001.
            note: Optional note to the claim coordinator, stored as return_note and readable on the case.

        Returns:
            submission_reference, status RETURNED, the derived return_reason_codes (such as COVERAGE_NOT_ACTIVE, RECEIPT_AMOUNT_MISMATCH, CARD_READ_MISSING, PLAN_YEAR_PAID_READ_MISSING, PRIOR_PAYMENT_ON_FILE, PLAN_NOT_REVIEWABLE), returned_at and return_note.
        """
        sub = self._submission(submission_reference) if isinstance(submission_reference, str) else None
        if sub is None:
            return _err("SUBMISSION_NOT_FOUND", "No review submission " + str(submission_reference) + " on this desk.", "submission_reference")
        if sub.status == "RETURNED":
            return _err("SUBMISSION_RETURNED", "Submission " + sub.submission_reference + " was already returned to ClaimDesk; a corrected package arrives as a new package_version.", "submission_reference")
        live = self._live_chain(sub.submission_reference)
        if live is not None:
            return _err("SUBMISSION_LOCKED", "Submission " + sub.submission_reference + " carries live determination " + live.determination_reference + "; withdraw it before returning the package.", "submission_reference")
        if note is not None and not isinstance(note, str):
            return _err("VALIDATION_ERROR", "note must be a string.", "note")
        gates = self._gates(sub, first_issuance=True)
        if not gates:
            return _err("NO_BLOCKING_GATE", "Submission " + sub.submission_reference + " passes every gate; issue a determination instead of returning it.", "submission_reference")
        sub.status = "RETURNED"
        sub.return_reason_codes = gates
        sub.returned_at = self._now_iso()
        sub.return_note = note
        sub.updated_at = sub.returned_at
        self._log(
            "SUBMISSION_RETURNED",
            "Package " + sub.package_reference + " v" + str(sub.package_version) + " returned to ClaimDesk for " + ", ".join(gates) + ".",
            submission_reference=sub.submission_reference,
            changed_fields=["status", "return_reason_codes", "returned_at", "return_note"],
            reason=",".join(gates),
        )
        return {
            "submission_reference": sub.submission_reference,
            "status": sub.status,
            "return_reason_codes": list(sub.return_reason_codes),
            "returned_at": sub.returned_at,
            "return_note": sub.return_note,
        }

    @tool
    def issue_determination(self, submission_reference: str, basis_summary: Optional[str] = None) -> dict:
        """Issue determination version 1 for a package whose gates all pass.

        Args:
            submission_reference: Case handle being adjudicated, e.g. RS-2026-0001.
            basis_summary: Optional plain-language basis statement stored on the version; it never overrides the computed figures.

        Returns:
            The chain header (determination_reference, claim and employee identity, current_version 1, standing LIVE, outcome, approved_amount_usd, employee_review_deadline) and version with its full reconciliation, basis references and reason codes. PayoutBook pays only against this reference.
        """
        sub = self._submission(submission_reference) if isinstance(submission_reference, str) else None
        if sub is None:
            return _err("SUBMISSION_NOT_FOUND", "No review submission " + str(submission_reference) + " on this desk.", "submission_reference")
        if sub.status == "RETURNED":
            return _err("SUBMISSION_RETURNED", "Submission " + sub.submission_reference + " was returned to ClaimDesk; a corrected package arrives as a new package_version.", "submission_reference")
        live = self._live_chain(sub.submission_reference)
        if live is not None:
            return _err("PACKAGE_ALREADY_DETERMINED", "Submission " + sub.submission_reference + " already carries live determination " + live.determination_reference + "; supersede it instead of issuing a new chain.", "submission_reference")
        if basis_summary is not None and not isinstance(basis_summary, str):
            return _err("VALIDATION_ERROR", "basis_summary must be a string.", "basis_summary")
        gates = self._gates(sub, first_issuance=True)
        if gates:
            return _err(gates[0], "Submission " + sub.submission_reference + " cannot be determined: " + ", ".join(gates) + ".", "submission_reference")
        computed = self._compute(sub)
        reference = self._alloc_determination_ref()
        version = self._build_version(sub, computed, None, None, basis_summary, reference, 1)
        det = Determination(
            determination_reference=reference,
            claim_reference=sub.claim_reference,
            employee_number=sub.employee_number,
            employee_display_name=sub.employee_display_name,
            plan_year=sub.plan_year,
            plan_code=sub.plan_code,
            service_date=sub.service_date,
            provider_name=sub.provider_name,
            submission_reference=sub.submission_reference,
            current_version=1,
            standing="LIVE",
            outcome=version.outcome,
            approved_amount_usd=version.approved_amount_usd,
            employee_review_deadline=version.employee_review_deadline,
            issued_at=version.issued_at,
        )
        self.config.determinations[reference] = det
        self.config.determination_versions[reference + "#v1"] = version
        sub.status = "DETERMINED"
        sub.updated_at = self._now_iso()
        self._log(
            "DETERMINATION_ISSUED",
            "Determination 1 issued " + version.outcome + " for " + str(_f(version.approved_amount_usd))
            + ", review deadline " + version.employee_review_deadline + ".",
            submission_reference=sub.submission_reference,
            determination_reference=reference,
            changed_fields=["status"],
        )
        return {**self._determination_out(det), "version": self._version_out(version)}

    @tool
    def supersede_determination(
        self,
        determination_reference: str,
        supersession_reason_code: Literal[
            "CARD_CHARGE_CORRECTED",
            "CARD_CHARGE_VOIDED",
            "PRIOR_PAYMENT_DISCOVERED",
            "RECEIPT_REPLACED",
            "COVERAGE_CORRECTED",
            "HEADER_CORRECTED",
            "ARITHMETIC_CORRECTION",
        ],
        basis_summary: Optional[str] = None,
    ) -> dict:
        """Issue version n+1 of a live determination on corrected evidence and retire version n.

        Args:
            determination_reference: The live chain to supersede, e.g. DET-2026-0001.
            supersession_reason_code: CARD_CHARGE_CORRECTED, CARD_CHARGE_VOIDED, PRIOR_PAYMENT_DISCOVERED, RECEIPT_REPLACED, COVERAGE_CORRECTED, HEADER_CORRECTED or ARITHMETIC_CORRECTION.
            basis_summary: Optional plain-language basis for the new version, stored with it.

        Returns:
            The refreshed chain header (current_version, standing LIVE, outcome, approved_amount_usd, employee_review_deadline) and versions with every numbered version, version n now SUPERSEDED and unpayable and version n+1 carrying the recomputed reconciliation.
        """
        det = self.config.determinations.get(determination_reference) if isinstance(determination_reference, str) else None
        if det is None:
            return _err("DETERMINATION_NOT_FOUND", "No determination " + str(determination_reference) + " on this desk.", "determination_reference")
        if det.standing == "WITHDRAWN":
            return _err("CHAIN_WITHDRAWN", "Determination " + det.determination_reference + " is withdrawn; adjudicate the case again under a new determination_reference.", "determination_reference")
        if supersession_reason_code not in SUPERSESSION_REASONS:
            return _err("VALIDATION_ERROR", "supersession_reason_code must be one of " + ", ".join(SUPERSESSION_REASONS) + ".", "supersession_reason_code")
        if basis_summary is not None and not isinstance(basis_summary, str):
            return _err("VALIDATION_ERROR", "basis_summary must be a string.", "basis_summary")
        sub = self._submission(det.submission_reference)
        if sub is None:
            return _err("SUBMISSION_NOT_FOUND", "The basis submission " + det.submission_reference + " of " + det.determination_reference + " is missing.", "determination_reference")
        if sub.status != "DETERMINED":
            return _err("SUBMISSION_LOCKED", "Submission " + sub.submission_reference + " is in status " + sub.status + "; only a DETERMINED case can be superseded.", "determination_reference")
        gates = self._gates(sub, first_issuance=False)
        if gates:
            return _err(gates[0], "The corrected evidence no longer supports a determination: " + ", ".join(gates) + "; withdraw the chain instead.", "determination_reference")
        computed = self._compute(sub)
        current = self._current_version(det)
        candidate = self._build_version(
            sub, computed, det.current_version, supersession_reason_code, basis_summary,
            det.determination_reference, det.current_version + 1,
        )
        if self._version_key(candidate) == self._version_key(current):
            return _err("NO_SUPERSESSION_BASIS", "Recomputation for " + det.determination_reference + " matches the current version; nothing would change.", "determination_reference")
        current.standing = "SUPERSEDED"
        self.config.determination_versions[det.determination_reference + "#v" + str(candidate.version_number)] = candidate
        det.current_version = candidate.version_number
        det.outcome = candidate.outcome
        det.approved_amount_usd = candidate.approved_amount_usd
        det.employee_review_deadline = candidate.employee_review_deadline
        sub.updated_at = self._now_iso()
        self._log(
            "DETERMINATION_SUPERSEDED",
            "Determination " + str(candidate.version_number) + " issued for " + det.determination_reference + ": "
            + candidate.outcome + " " + str(_f(candidate.approved_amount_usd)) + " (" + supersession_reason_code + ").",
            submission_reference=sub.submission_reference,
            determination_reference=det.determination_reference,
            changed_fields=["current_version", "outcome", "approved_amount_usd", "employee_review_deadline"],
            reason=supersession_reason_code,
        )
        return {
            **self._determination_out(det),
            "versions": [self._version_out(v) for v in self._versions(det.determination_reference)],
        }

    @tool
    def withdraw_determination(
        self,
        determination_reference: str,
        reason_code: Literal[
            "ISSUED_IN_ERROR",
            "WRONG_EMPLOYEE",
            "WRONG_CLAIM",
            "DUPLICATE_OF_EXISTING_DETERMINATION",
        ],
        note: str,
    ) -> dict:
        """Withdraw a determination chain issued on a wholly wrong basis, leaving it readable and unpayable.

        Args:
            determination_reference: The chain to withdraw, e.g. DET-2026-0001.
            reason_code: ISSUED_IN_ERROR, WRONG_EMPLOYEE, WRONG_CLAIM or DUPLICATE_OF_EXISTING_DETERMINATION.
            note: Reviewer's explanation of the withdrawal, stored with the chain and readable later.

        Returns:
            The withdrawn chain header with standing WITHDRAWN, withdrawn_reason_code, withdrawn_at, withdrawal_note and the basis submission_status (RECEIVED so the case can be corrected, returned or re-adjudicated under a new determination_reference).
        """
        det = self.config.determinations.get(determination_reference) if isinstance(determination_reference, str) else None
        if det is None:
            return _err("DETERMINATION_NOT_FOUND", "No determination " + str(determination_reference) + " on this desk.", "determination_reference")
        if det.standing == "WITHDRAWN":
            return _err("CHAIN_WITHDRAWN", "Determination " + det.determination_reference + " is already withdrawn.", "determination_reference")
        if reason_code not in WITHDRAWAL_REASONS:
            return _err("VALIDATION_ERROR", "reason_code must be one of " + ", ".join(WITHDRAWAL_REASONS) + ".", "reason_code")
        if not isinstance(note, str) or not note.strip():
            return _err("VALIDATION_ERROR", "note is required and must be a non-blank explanation of the withdrawal.", "note")
        current = self._current_version(det)
        current.standing = "WITHDRAWN"
        det.standing = "WITHDRAWN"
        det.withdrawn_reason_code = reason_code
        det.withdrawn_at = self._now_iso()
        det.withdrawal_note = note
        sub = self._submission(det.submission_reference)
        if sub is not None:
            sub.status = "RECEIVED"
            sub.updated_at = det.withdrawn_at
        self._log(
            "DETERMINATION_WITHDRAWN",
            "Determination " + det.determination_reference + " withdrawn (" + reason_code + "); it is readable and unpayable.",
            submission_reference=det.submission_reference,
            determination_reference=det.determination_reference,
            changed_fields=["standing", "withdrawn_reason_code"],
            reason=reason_code,
        )
        return {
            **self._determination_out(det),
            "withdrawn_at": det.withdrawn_at,
            "withdrawal_note": det.withdrawal_note,
            "submission_status": sub.status if sub is not None else None,
        }

    @tool
    def get_determination(self, determination_reference: str) -> dict:
        """Read one determination chain in full, with every version and its freshness on read.

        Args:
            determination_reference: The chain to read, e.g. DET-2026-0001.

        Returns:
            The chain header plus versions in version order, each with its standing, basis references, reconciliation, outcome, reason codes, deadline and issue instant, and a freshness block for the current version (stale, stale_reasons, arithmetic_consistent).
        """
        det = self.config.determinations.get(determination_reference) if isinstance(determination_reference, str) else None
        if det is None:
            return _err("DETERMINATION_NOT_FOUND", "No determination " + str(determination_reference) + " on this desk.", "determination_reference")
        current = self._current_version(det)
        stale_reasons: List[str] = []
        if det.standing == "LIVE":
            stale_reasons = self._stale_reasons(det, current)
        return {
            **self._determination_out(det),
            "versions": [self._version_out(v) for v in self._versions(det.determination_reference)],
            "freshness": {
                "stale": bool(stale_reasons),
                "stale_reasons": stale_reasons,
                "arithmetic_consistent": self._arithmetic_ok(current),
            },
        }

    @tool
    def list_determinations(
        self,
        employee_number: Optional[str] = None,
        claim_reference: Optional[str] = None,
        service_date_from: Optional[str] = None,
        service_date_to: Optional[str] = None,
        standing: Optional[Literal["LIVE", "WITHDRAWN"]] = None,
        outcome: Optional[Literal["APPROVED", "PARTIALLY_APPROVED", "DENIED"]] = None,
        page: int = 1,
        page_size: int = 20,
    ) -> dict:
        """List issued determination chains, filtered and paginated.

        Args:
            employee_number: Exact employee number filter, e.g. "2481".
            claim_reference: Exact claim reference filter.
            service_date_from: Inclusive lower bound on service_date, YYYY-MM-DD.
            service_date_to: Inclusive upper bound on service_date, YYYY-MM-DD.
            standing: LIVE or WITHDRAWN, the chain's standing.
            outcome: APPROVED, PARTIALLY_APPROVED or DENIED, the current version's outcome.
            page: 1-based page number, default 1.
            page_size: Rows per page, 1 to 100, default 20.

        Returns:
            items of chain summaries (determination_reference, claim, employee, service date, current_version, standing, outcome, approved_amount_usd, employee_review_deadline, issued_at) plus page, page_size and total.
        """
        try:
            p = _int(page, "page", minimum=1)
            size = _int(page_size, "page_size", minimum=1, maximum=100)
            low = _date(service_date_from, "service_date_from") if service_date_from is not None else None
            high = _date(service_date_to, "service_date_to") if service_date_to is not None else None
            claim_filter = _text(claim_reference, "claim_reference", required=False)
            employee_filter = _text(employee_number, "employee_number", required=False)
            if standing is not None:
                if not isinstance(standing, str) or standing not in ("LIVE", "WITHDRAWN"):
                    raise _Invalid("standing", "standing must be LIVE or WITHDRAWN.")
            if outcome is not None:
                if not isinstance(outcome, str) or outcome not in ("APPROVED", "PARTIALLY_APPROVED", "DENIED"):
                    raise _Invalid("outcome", "outcome must be APPROVED, PARTIALLY_APPROVED or DENIED.")
        except _Invalid as exc:
            return _err("VALIDATION_ERROR", exc.message, exc.field)
        rows: List[dict] = []
        for det in self.config.determinations.values():
            if employee_filter is not None and det.employee_number != employee_filter:
                continue
            if claim_filter is not None and det.claim_reference != claim_filter:
                continue
            if low is not None and date.fromisoformat(det.service_date) < low:
                continue
            if high is not None and date.fromisoformat(det.service_date) > high:
                continue
            if standing is not None and det.standing != standing:
                continue
            if outcome is not None and det.outcome != outcome:
                continue
            rows.append(self._determination_out(det))
        rows.sort(key=lambda row: row["determination_reference"])
        rows.sort(key=lambda row: _instant(row["issued_at"], "issued_at"), reverse=True)
        total = len(rows)
        start = (p - 1) * size
        return {"items": rows[start:start + size], "page": p, "page_size": size, "total": total}

    @tool
    def list_review_events(
        self,
        submission_reference: Optional[str] = None,
        determination_reference: Optional[str] = None,
        page: int = 1,
        page_size: int = 50,
    ) -> dict:
        """Read the append-only trail for a case or a determination chain.

        Args:
            submission_reference: Case handle to trace, e.g. RS-2026-0001.
            determination_reference: Chain to trace, e.g. DET-2026-0001.
            page: 1-based page number, default 1.
            page_size: Rows per page, 1 to 200, default 50.

        Returns:
            items of events in occurred_at ascending order, each with event_reference, type, instant, changed_fields, retained reason and summary, plus page, page_size and total. An unknown reference yields an empty page.
        """
        if (submission_reference is None) == (determination_reference is None):
            return _err("INVALID_FILTER", "Supply exactly one of submission_reference or determination_reference.", "determination_reference")
        try:
            p = _int(page, "page", minimum=1)
            size = _int(page_size, "page_size", minimum=1, maximum=200)
        except _Invalid as exc:
            return _err("VALIDATION_ERROR", exc.message, exc.field)
        rows = []
        for event in self.config.events.values():
            if submission_reference is not None and event.submission_reference != submission_reference:
                continue
            if determination_reference is not None and event.determination_reference != determination_reference:
                continue
            rows.append(self._event_out(event))
        rows.sort(key=lambda row: row["event_reference"])
        rows.sort(key=lambda row: _instant(row["occurred_at"], "occurred_at"))
        total = len(rows)
        start = (p - 1) * size
        return {"items": rows[start:start + size], "page": p, "page_size": size, "total": total}

    @tool
    def get_determination_standing(
        self,
        determination_reference: str,
        version_number: Optional[int] = None,
    ) -> dict:
        """Serve the payable standing of a named determination version to the payout desk.

        Args:
            determination_reference: The chain whose standing is read, e.g. DET-2026-0001.
            version_number: Version to check; defaults to the chain's current version.

        Returns:
            payable with payable_reasons (CHAIN_WITHDRAWN, VERSION_SUPERSEDED, STALE_CARD_EVIDENCE, STALE_RECEIPT_EVIDENCE, STALE_COVERAGE_EVIDENCE, STALE_PRIOR_EVIDENCE, STALE_PLAN_YEAR_READ, HEADER_CHANGED, ARITHMETIC_INCONSISTENT), the claim and service identity, outcome, approved_amount_usd, employee_review_deadline, the reconciliation, and payment_on_file with payment_references and paid_total_usd.
        """
        det = self.config.determinations.get(determination_reference) if isinstance(determination_reference, str) else None
        if det is None:
            return _err("DETERMINATION_NOT_FOUND", "No determination " + str(determination_reference) + " on this desk.", "determination_reference")
        try:
            wanted = _int(version_number, "version_number", minimum=1) if version_number is not None else det.current_version
        except _Invalid as exc:
            return _err("VALIDATION_ERROR", exc.message, exc.field)
        version = None
        for row in self._versions(det.determination_reference):
            if row.version_number == wanted:
                version = row
                break
        if version is None:
            return _err("VERSION_NOT_FOUND", "Determination " + det.determination_reference + " has no version " + str(wanted) + ".", "version_number")
        reasons: List[str] = []
        if det.standing == "WITHDRAWN":
            reasons.append("CHAIN_WITHDRAWN")
        if version.version_number != det.current_version or version.standing != "LIVE":
            reasons.append("VERSION_SUPERSEDED")
        if not self._arithmetic_ok(version):
            reasons.append("ARITHMETIC_INCONSISTENT")
        if det.standing == "LIVE" and version.version_number == det.current_version:
            reasons.extend(self._stale_reasons(det, version))
        sub = self._submission(version.basis_submission_reference)
        payment_refs: List[str] = []
        paid_total = Decimal("0.00")
        if sub is not None:
            payment_refs, paid_total = self._payment_on_file(sub, det.claim_reference)
        return {
            "determination_reference": det.determination_reference,
            "version_number": version.version_number,
            "chain_standing": det.standing,
            "version_standing": version.standing,
            "payable": not reasons,
            "payable_reasons": reasons,
            "claim_reference": det.claim_reference,
            "employee_number": det.employee_number,
            "plan_year": det.plan_year,
            "plan_code": det.plan_code,
            "service_date": det.service_date,
            "provider_name": det.provider_name,
            "outcome": version.outcome,
            "approved_amount_usd": _f(version.approved_amount_usd),
            "employee_review_deadline": version.employee_review_deadline,
            "issued_at": version.issued_at,
            "reconciliation": {
                "billed_amount_usd": _f(version.billed_amount_usd),
                "card_total_applied_usd": _f(version.card_total_applied_usd),
                "prior_reimbursements_applied_usd": _f(version.prior_reimbursements_applied_usd),
                "eligible_out_of_pocket_usd": _f(version.eligible_out_of_pocket_usd),
                "fsa_election_usd": _f(version.fsa_election_usd),
                "plan_year_reimbursed_usd": _f(version.plan_year_reimbursed_usd),
                "fsa_remaining_usd": _f(version.fsa_remaining_usd),
            },
            "payment_on_file": bool(payment_refs),
            "payment_references": payment_refs,
            "paid_total_usd": _f(paid_total),
        }

    @tool
    def get_reference_data(self) -> dict:
        """Serve the closed catalogs and plan constants this desk enforces.

        Returns:
            plan_codes with their reviewable flag, coverage statuses, determination outcomes and standings, basis reason codes, return codes, supersession and withdrawal reason codes, card line and prior-read statuses, eligible service types, and the plan constants (plan year dates, filing window, review window, currency, decimals, time zone, office hours).
        """
        return {
            "plan_codes": [
                {"code": "MED-CHOICE", "label": "medical", "reviewable": False},
                {"code": "FSA-HLTH", "label": "health FSA", "reviewable": True},
                {"code": "FSA-DEP", "label": "dependent-care FSA", "reviewable": False},
            ],
            "coverage_statuses": list(COVERAGE_STATUSES),
            "claim_state_codes": ["RECEIVED", "AWAITING-DOCS", "IN-REVIEW", "DETERMINED", "PAID", "RETURNED"],
            "submission_statuses": ["RECEIVED", "DETERMINED", "RETURNED"],
            "outcomes": ["APPROVED", "PARTIALLY_APPROVED", "DENIED"],
            "standings": ["LIVE", "SUPERSEDED", "WITHDRAWN"],
            "basis_reason_codes": [
                "CARD_PAYMENT_OFFSET",
                "PRIOR_REIMBURSEMENT_OFFSET",
                "ELECTION_BALANCE_LIMIT",
                "FILED_AFTER_DEADLINE",
                "INELIGIBLE_EXPENSE_TYPE",
                "NO_ELIGIBLE_BALANCE",
                "ELECTION_EXHAUSTED",
            ],
            "return_codes": [
                "COVERAGE_NOT_ACTIVE",
                "SERVICE_OUTSIDE_COVERAGE",
                "RECEIPT_NOT_ACCEPTED",
                "RECEIPT_AMOUNT_MISMATCH",
                "RECEIPT_PROVIDER_MISMATCH",
                "CARD_READ_MISSING",
                "PLAN_YEAR_PAID_READ_MISSING",
                "PACKAGE_ALREADY_DETERMINED",
                "PRIOR_PAYMENT_ON_FILE",
                "PLAN_NOT_REVIEWABLE",
            ],
            "supersession_reason_codes": list(SUPERSESSION_REASONS),
            "withdrawal_reason_codes": list(WITHDRAWAL_REASONS),
            "card_line_statuses": ["POSTED", "CORRECTED", "VOIDED"],
            "prior_read_statuses": ["POSTED", "VOIDED"],
            "service_types": list(SERVICE_TYPES),
            "plan_constants": {
                "plan_year_start": PLAN_START.isoformat(),
                "plan_year_end": PLAN_END.isoformat(),
                "filing_window_days": FILING_WINDOW_DAYS,
                "employee_review_window_days": REVIEW_WINDOW_DAYS,
                "currency": "USD",
                "amount_decimals": 2,
                "time_zone": "America/New_York",
                "office_hours": "08:00-17:00 Mon-Fri",
            },
        }


DATABASE_SCHEMA = [
    CoverageRead,
    ReceiptRead,
    PlanYearPaidRead,
    CardLine,
    CardRead,
    PriorReimbursementRead,
    DeterminationVersion,
    Determination,
    ReviewEvent,
    ReviewSubmission,
    ReviewDeskState,
]

TOOL_CLASS = ReviewDesk
