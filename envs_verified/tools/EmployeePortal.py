"""EmployeePortal — Harlow Foods' signed-in employee self-service view.

Elena Marsh (employee 2481) reads her own plan-year-2026 health-FSA reimbursement
claim: the state label ClaimDesk publishes, any document request with its due date,
the numbered determination with its approved USD amount and review deadline, and the
posted payment with its date and reference. Peer facts arrive only through the
mirroring tools; the employee can read them but cannot set them.
"""

from __future__ import annotations

from datetime import date, datetime, timezone
from decimal import Decimal, ROUND_HALF_UP
from typing import Annotated, Dict, List, Literal, Optional
from zoneinfo import ZoneInfo

from pydantic import BaseModel, Field

from src.utils.decorator import tool

LOCAL_TZ = ZoneInfo("America/New_York")
SIGNED_IN_EMPLOYEE = "2481"
PLAN_YEAR = 2026
PLAN_YEAR_START = date(2026, 1, 1)
PLAN_YEAR_END = date(2026, 12, 31)
OPENING_CLAIM_REFERENCE = "CLM-2026-00481"
CENT = Decimal("0.01")

CLAIM_STATES: List[Dict[str, str]] = [
    {"code": "RECEIVED", "label": "Received", "meaning": "Filed; nothing verified yet"},
    {"code": "AWAITING-DOCS", "label": "Documents needed", "meaning": "A request with a due date is open; no amount"},
    {"code": "IN-REVIEW", "label": "Under review", "meaning": "Package with the reviewer"},
    {"code": "DETERMINED", "label": "Decision issued", "meaning": "A live determination with amount and deadline"},
    {"code": "PAID", "label": "Paid", "meaning": "A posted payment with date and reference"},
    {"code": "RETURNED", "label": "Returned", "meaning": "Closed without payment on a return reason"},
]
CLAIM_STATE_CODES = [row["code"] for row in CLAIM_STATES]
CLAIM_STATE_LABELS = {row["code"]: row["label"] for row in CLAIM_STATES}

PLAN_CODES: List[Dict[str, str]] = [
    {"code": "MED-CHOICE", "label": "Medical"},
    {"code": "FSA-HLTH", "label": "Health FSA"},
    {"code": "FSA-DEP", "label": "Dependent-care FSA"},
]
PLAN_CODE_VALUES = [row["code"] for row in PLAN_CODES]

DOC_REQUEST_REASONS = [
    "MISSING_PAGE",
    "UNREADABLE_TOTAL",
    "PROVIDER_MISMATCH",
    "SERVICE_DATE_MISMATCH",
    "BILLED_TOTAL_MISMATCH",
]
DOC_CLOSE_REASONS = ["satisfied", "withdrawn", "superseded"]
CLAIM_WITHDRAW_REASONS = ["WRONG_EMPLOYEE", "DUPLICATE_MIRROR", "SOURCE_WITHDRAWN"]
PAYMENT_VOID_REASONS = ["POSTING_ERROR", "DUPLICATE_PAYMENT", "PAYMENT_RETURNED"]
EVENT_TYPES = [
    "CLAIM_MIRRORED",
    "CLAIM_WITHDRAWN",
    "HEADER_VERSION_MIRRORED",
    "HEADER_CORRECTED",
    "STATE_CHANGED",
    "DOCUMENT_REQUEST_OPENED",
    "DOCUMENT_REQUEST_CLOSED",
    "DOCUMENT_REQUEST_ACKNOWLEDGED",
    "DETERMINATION_RECORDED",
    "DETERMINATION_SUPERSEDED",
    "DETERMINATION_WITHDRAWN",
    "PAYMENT_RECORDED",
    "PAYMENT_VOIDED",
]

DateTimeStr = Annotated[str, Field(json_schema_extra={"format": "date-time"})]
DateStr = Annotated[str, Field(json_schema_extra={"format": "date"})]


# ----------------------------------------------------------------------
# parsing / formatting helpers
# ----------------------------------------------------------------------
def _parse_instant(value: object) -> Optional[datetime]:
    """Parse an offset-bearing ISO-8601 instant; None when unusable."""
    if not isinstance(value, str):
        return None
    text = value.strip()
    if not text:
        return None
    if text.endswith("Z") or text.endswith("z"):
        text = text[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        return None
    if parsed.tzinfo is None:
        return None
    return parsed


def _parse_calendar_date(value: object) -> Optional[date]:
    """Parse a strict YYYY-MM-DD calendar date; None when it does not round-trip."""
    if not isinstance(value, str):
        return None
    try:
        parsed = date.fromisoformat(value)
    except ValueError:
        return None
    if parsed.isoformat() != value:
        return None
    return parsed


def _local_date(moment: datetime) -> date:
    return moment.astimezone(LOCAL_TZ).date()


def _local_iso(moment: datetime) -> str:
    return moment.astimezone(LOCAL_TZ).isoformat()


def _instant_key(value: object) -> datetime:
    parsed = _parse_instant(value)
    if parsed is None:
        return datetime(1970, 1, 1, tzinfo=timezone.utc)
    return parsed


def _money(value: object) -> Optional[Decimal]:
    """Convert a JSON number to a USD amount at cent precision."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    try:
        amount = Decimal(str(value))
    except Exception:
        return None
    if not amount.is_finite():
        return None
    return amount.quantize(CENT, rounding=ROUND_HALF_UP)


def _error(code: str, message: str, field: Optional[str] = None) -> dict:
    body: Dict[str, str] = {"code": code, "message": message}
    if field is not None:
        body["field"] = field
    return {"error": body}


# ----------------------------------------------------------------------
# state models
# ----------------------------------------------------------------------
class PortalAccount(BaseModel):
    """The signed-in employee and the authorization scope of every read."""

    employee_number: str = Field(description="Harlow Foods employee number of the signed-in claimant.")
    display_name: str = Field(description="Employee-facing name shown in the portal header.")
    plan_year_scope: int = Field(description="Plan year this portal view covers.")
    account_status: Literal["ACTIVE"] = Field(description="ACTIVE while the account may read.")
    preferred_timezone: str = Field(description="IANA zone used for every local date the portal displays.")


class ClaimNotice(BaseModel):
    """The portal's mirror of one ClaimDesk reimbursement claim."""

    claim_reference: str = Field(description="Shared claim reference every record cites.")
    employee_number: str = Field(description="Employee the claim belongs to.")
    plan_year: int = Field(description="Plan year stated at intake.")
    filed_at: str = Field(description="Instant ClaimDesk recorded the filing.")
    filing_deadline: str = Field(description="Last date to file, supplied by ClaimDesk.")
    current_claim_version: int = Field(ge=1, description="Header version presented as the claim header.")
    current_state: Literal["RECEIVED", "AWAITING-DOCS", "IN-REVIEW", "DETERMINED", "PAID", "RETURNED"] = Field(
        description="Claim state label mirrored from ClaimDesk."
    )
    state_changed_at: str = Field(description="Instant the current state label was published.")
    last_mirrored_at: str = Field(description="Instant the portal last recorded anything for this claim.")
    standing: Literal["ACTIVE", "WITHDRAWN"] = Field(description="ACTIVE while the notice is a live case.")
    withdrawn_reason_code: Optional[Literal["WRONG_EMPLOYEE", "DUPLICATE_MIRROR", "SOURCE_WITHDRAWN"]] = Field(
        description="Why the notice was retired; null while standing is ACTIVE."
    )


class ClaimHeaderVersion(BaseModel):
    """Immutable numbered snapshot of the claim header."""

    claim_reference: str = Field(description="Claim this header version belongs to.")
    version_number: int = Field(ge=1, description="Portal-side sequence per claim, starting at 1.")
    source: Literal["PEER", "LOCAL_CORRECTION"] = Field(description="PEER or LOCAL_CORRECTION.")
    source_version_number: Optional[int] = Field(description="ClaimDesk version number for a PEER version; null for a local correction.")
    supersedes_version: Optional[int] = Field(description="version_number this version replaced; null for version 1.")
    plan_year: int = Field(description="Plan year of the header facts.")
    plan_code: Literal["MED-CHOICE", "FSA-HLTH", "FSA-DEP"] = Field(description="Plan the claim is filed under.")
    service_date: str = Field(description="America/New_York service date, YYYY-MM-DD.")
    provider_name: str = Field(description="Provider named on the claim.")
    billed_amount_usd: float = Field(gt=0, description="Billed total in USD to the cent.")
    service_type: Optional[str] = Field(description="Category label supplied by ClaimDesk; null when not supplied.")
    reason_code: Optional[str] = Field(description="Why the version was minted; null for version 1.")
    recorded_at: str = Field(description="Instant the version was recorded in the portal.")


class DocumentRequest(BaseModel):
    """The employee-visible document request and its due date."""

    request_reference: str = Field(description="Identifier the coordinator published for the request.")
    claim_reference: str = Field(description="Claim the request belongs to.")
    outstanding_documents: List[str] = Field(description="Items the coordinator named.")
    documents_due_date: str = Field(description="Date the documents are due, supplied by ClaimDesk.")
    reason_code: Literal[
        "MISSING_PAGE",
        "UNREADABLE_TOTAL",
        "PROVIDER_MISMATCH",
        "SERVICE_DATE_MISMATCH",
        "BILLED_TOTAL_MISMATCH",
    ] = Field(description="Why the documents were requested.")
    requested_at: str = Field(description="Instant the request was published.")
    status: Literal["OPEN", "CLOSED"] = Field(description="OPEN while the employee still owes documents.")
    closed_at: Optional[str] = Field(description="Instant the request closed; null while OPEN.")
    close_reason_code: Optional[Literal["satisfied", "withdrawn", "superseded"]] = Field(
        description="satisfied, withdrawn or superseded; null while OPEN."
    )
    superseded_by_request_reference: Optional[str] = Field(description="Request that replaced this one when superseded.")
    acknowledged_by_employee_at: Optional[str] = Field(description="Instant the claimant marked the request as seen.")


class DeterminationNotice(BaseModel):
    """The portal's mirror of one numbered ReviewDesk determination version."""

    determination_reference: str = Field(description="Numbered determination the reviewer issued.")
    version_number: int = Field(ge=1, description="Version of that determination, starting at 1.")
    claim_reference: str = Field(description="Claim the determination decides.")
    claim_version_basis: int = Field(ge=1, description="Header version the decision rests on.")
    outcome: str = Field(description="Outcome label exactly as ReviewDesk supplied it.")
    approved_amount_usd: float = Field(ge=0, description="USD payout approved, to the cent.")
    employee_review_deadline: str = Field(description="Last date the employee may ask for a review.")
    issued_at: str = Field(description="Instant the reviewer issued the version.")
    mirrored_at: str = Field(description="Instant the portal recorded the version.")
    standing: Literal["CURRENT", "SUPERSEDED", "WITHDRAWN"] = Field(description="CURRENT, SUPERSEDED or WITHDRAWN.")
    supersedes_version: Optional[int] = Field(description="version_number this version replaced; null for version 1.")
    supersession_reason_code: Optional[str] = Field(description="Why the version was superseded or withdrawn.")


class PaymentNotice(BaseModel):
    """The portal's mirror of the accountant's posted reimbursement."""

    payment_reference: str = Field(description="The accountant's payment reference; unique for good.")
    claim_reference: str = Field(description="Claim the payment reimburses.")
    determination_reference: str = Field(description="Determination chain the payment is paid against.")
    determination_version: int = Field(ge=1, description="Version of that determination paid.")
    paid_amount_usd: float = Field(ge=0, description="USD posted, to the cent.")
    payment_date: str = Field(description="America/New_York date the reimbursement is dated.")
    run_date: str = Field(description="Thursday payment-run date, America/New_York.")
    posted_at: str = Field(description="Instant the accountant posted the payment.")
    mirrored_at: str = Field(description="Instant the portal recorded the payment.")
    standing: Literal["POSTED", "VOIDED"] = Field(description="POSTED while it reads as money received.")
    void_reason_code: Optional[Literal["POSTING_ERROR", "DUPLICATE_PAYMENT", "PAYMENT_RETURNED"]] = Field(
        description="Why the payment was voided; null otherwise."
    )


class PortalEvent(BaseModel):
    """Append-only trail entry of what the employee's view recorded."""

    event_id: str = Field(description="Portal-local identifier, sequential (PEV-000001 upward).")
    employee_number: str = Field(description="Signed-in employee the event belongs to.")
    claim_reference: str = Field(description="Claim the event concerns.")
    event_type: Literal[
        "CLAIM_MIRRORED",
        "CLAIM_WITHDRAWN",
        "HEADER_VERSION_MIRRORED",
        "HEADER_CORRECTED",
        "STATE_CHANGED",
        "DOCUMENT_REQUEST_OPENED",
        "DOCUMENT_REQUEST_CLOSED",
        "DOCUMENT_REQUEST_ACKNOWLEDGED",
        "DETERMINATION_RECORDED",
        "DETERMINATION_SUPERSEDED",
        "DETERMINATION_WITHDRAWN",
        "PAYMENT_RECORDED",
        "PAYMENT_VOIDED",
    ] = Field(description="Kind of change recorded.")
    subject_reference: str = Field(description="Reference of the record the event is about.")
    occurred_at: str = Field(description="Instant the mirrored fact happened, as supplied by the peer desk.")
    local_date: str = Field(description="America/New_York calendar date of occurred_at.")
    reason_code: Optional[str] = Field(description="Reason code carried by the underlying record; null otherwise.")
    summary: str = Field(description="One employee-facing sentence describing the change.")


def _opening_account() -> PortalAccount:
    return PortalAccount(
        employee_number=SIGNED_IN_EMPLOYEE,
        display_name="Elena Marsh",
        plan_year_scope=PLAN_YEAR,
        account_status="ACTIVE",
        preferred_timezone="America/New_York",
    )


def _opening_claims() -> Dict[str, ClaimNotice]:
    return {
        OPENING_CLAIM_REFERENCE: ClaimNotice(
            claim_reference=OPENING_CLAIM_REFERENCE,
            employee_number=SIGNED_IN_EMPLOYEE,
            plan_year=PLAN_YEAR,
            filed_at="2026-07-14T15:20:00-04:00",
            filing_deadline="2026-09-27",
            current_claim_version=1,
            current_state="RECEIVED",
            state_changed_at="2026-07-14T15:20:00-04:00",
            last_mirrored_at="2026-07-20T10:00:00-04:00",
            standing="ACTIVE",
            withdrawn_reason_code=None,
        )
    }


def _opening_versions() -> Dict[str, ClaimHeaderVersion]:
    version = ClaimHeaderVersion(
        claim_reference=OPENING_CLAIM_REFERENCE,
        version_number=1,
        source="PEER",
        source_version_number=1,
        supersedes_version=None,
        plan_year=PLAN_YEAR,
        plan_code="FSA-HLTH",
        service_date="2026-06-29",
        provider_name="Riverbend Urgent Care",
        billed_amount_usd=486.0,
        service_type="URGENT_CARE",
        reason_code=None,
        recorded_at="2026-07-20T10:00:00-04:00",
    )
    return {f"{OPENING_CLAIM_REFERENCE}#1": version}


def _opening_events() -> Dict[str, PortalEvent]:
    event = PortalEvent(
        event_id="PEV-000001",
        employee_number=SIGNED_IN_EMPLOYEE,
        claim_reference=OPENING_CLAIM_REFERENCE,
        event_type="CLAIM_MIRRORED",
        subject_reference=OPENING_CLAIM_REFERENCE,
        occurred_at="2026-07-14T15:20:00-04:00",
        local_date="2026-07-14",
        reason_code=None,
        summary="Claim for the 2026-06-29 visit to Riverbend Urgent Care was recorded as Received",
    )
    return {"PEV-000001": event}


class BenefitsPortalState(BaseModel):
    """Complete EmployeePortal state."""

    current_time: str = Field(default="2026-07-20T14:00:00+00:00", description="Environment clock (UTC ISO-8601).")
    event_seq: int = Field(default=1, ge=0, description="Next portal event sequence number.")
    account: PortalAccount = Field(default_factory=_opening_account, description="Signed-in employee.")
    claims: Dict[str, ClaimNotice] = Field(default_factory=_opening_claims, description="Live claim notices keyed by claim_reference.")
    archived_claims: Dict[str, ClaimNotice] = Field(default_factory=dict, description="Withdrawn claim notices kept for history.")
    claim_versions: Dict[str, ClaimHeaderVersion] = Field(
        default_factory=_opening_versions, description="Header versions keyed by '<claim_reference>#<version_number>'."
    )
    document_requests: Dict[str, DocumentRequest] = Field(default_factory=dict, description="Document requests keyed by request_reference.")
    determinations: Dict[str, DeterminationNotice] = Field(
        default_factory=dict, description="Determination versions keyed by '<determination_reference>#<version_number>'."
    )
    payments: Dict[str, PaymentNotice] = Field(default_factory=dict, description="Payment notices keyed by payment_reference.")
    events: Dict[str, PortalEvent] = Field(default_factory=_opening_events, description="Append-only portal trail keyed by event_id.")


AUTHORING_POLICY = {
    "seed": [
        "/account",
        "/claims",
        "/claim_versions",
        "/document_requests",
        "/determinations",
        "/payments",
    ],
    "advance": [],
    "protected": [
        "/event_seq",
        "/events",
        "/account/employee_number",
        "/account/plan_year_scope",
        "/account/preferred_timezone",
        "/claims/*/employee_number",
        "/claims/*/claim_reference",
    ],
    "collections": {
        "/claims": {"key": "claim_reference"},
        "/document_requests": {"key": "request_reference"},
        "/payments": {"key": "payment_reference"},
    },
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Domain invariants for Seed/Advance edits to the portal state."""
    account = after.get("account") or {}
    employee = account.get("employee_number")
    claims = after.get("claims") or {}
    archived = after.get("archived_claims") or {}
    versions = after.get("claim_versions") or {}
    requests = after.get("document_requests") or {}
    determinations = after.get("determinations") or {}
    payments = after.get("payments") or {}
    events = after.get("events") or {}

    known_refs = set(claims) | {row.get("claim_reference") for row in archived.values()}
    for key in archived:
        if key in claims:
            raise ValueError(f"claim {key}: archived and live notices may not share a key")

    for key, claim in claims.items():
        if claim.get("claim_reference") != key:
            raise ValueError(f"claim {key}: claim_reference must equal the collection key {key}")
        if claim.get("employee_number") != employee:
            raise ValueError(
                f"claim {key}: employee_number {claim.get('employee_number')} is not the signed-in employee {employee}"
            )
        version_key = f"{key}#{claim.get('current_claim_version')}"
        if version_key not in versions:
            raise ValueError(f"claim {key}: current_claim_version {claim.get('current_claim_version')} has no header version {version_key}")

    for key, version in versions.items():
        ref = version.get("claim_reference")
        if key != f"{ref}#{version.get('version_number')}":
            raise ValueError(f"header version {key}: key must be '<claim_reference>#<version_number>'")
        if ref not in known_refs:
            raise ValueError(f"header version {key}: claim {ref} is not held by the portal")
        if version.get("plan_code") not in PLAN_CODE_VALUES:
            raise ValueError(f"header version {key}: plan_code {version.get('plan_code')} is not a shared plan code")
        service = _parse_calendar_date(version.get("service_date"))
        if service is None or not (PLAN_YEAR_START <= service <= PLAN_YEAR_END):
            raise ValueError(f"header version {key}: service_date {version.get('service_date')} must fall inside plan year 2026")
        amount = _money(version.get("billed_amount_usd"))
        if amount is None or amount <= 0:
            raise ValueError(f"header version {key}: billed_amount_usd must be greater than zero")

    for key, request in requests.items():
        if request.get("request_reference") != key:
            raise ValueError(f"document request {key}: request_reference must equal the collection key {key}")
        ref = request.get("claim_reference")
        if ref not in known_refs:
            raise ValueError(f"document request {key}: claim {ref} is not held by the portal")
        if request.get("reason_code") not in DOC_REQUEST_REASONS:
            raise ValueError(f"document request {key}: reason_code {request.get('reason_code')} is not a document-request reason")
        if request.get("status") == "OPEN" and request.get("close_reason_code") is not None:
            raise ValueError(f"document request {key}: an OPEN request may not carry close_reason_code")
        if request.get("status") == "CLOSED" and request.get("close_reason_code") not in DOC_CLOSE_REASONS:
            raise ValueError(f"document request {key}: a CLOSED request needs close_reason_code satisfied/withdrawn/superseded")

    for key, determination in determinations.items():
        ref = determination.get("claim_reference")
        if key != f"{determination.get('determination_reference')}#{determination.get('version_number')}":
            raise ValueError(f"determination {key}: key must be '<determination_reference>#<version_number>'")
        if ref not in known_refs:
            raise ValueError(f"determination {key}: claim {ref} is not held by the portal")
        basis_key = f"{ref}#{determination.get('claim_version_basis')}"
        if basis_key not in versions:
            raise ValueError(f"determination {key}: claim_version_basis {basis_key} is not a held header version")
        amount = _money(determination.get("approved_amount_usd"))
        if amount is None or amount < 0:
            raise ValueError(f"determination {key}: approved_amount_usd must be zero or greater")

    for key, payment in payments.items():
        if payment.get("payment_reference") != key:
            raise ValueError(f"payment {key}: payment_reference must equal the collection key {key}")
        ref = payment.get("claim_reference")
        if ref not in known_refs:
            raise ValueError(f"payment {key}: claim {ref} is not held by the portal")
        det_key = f"{payment.get('determination_reference')}#{payment.get('determination_version')}"
        determination = determinations.get(det_key)
        if determination is None:
            raise ValueError(f"payment {key}: determination version {det_key} is not held by the portal")
        if _money(payment.get("paid_amount_usd")) != _money(determination.get("approved_amount_usd")):
            raise ValueError(f"payment {key}: paid_amount_usd must equal the determination's approved amount")
        if payment.get("payment_date") != payment.get("run_date"):
            raise ValueError(f"payment {key}: payment_date must equal run_date")
        run_date = _parse_calendar_date(payment.get("run_date"))
        if run_date is None or run_date.weekday() != 3:
            raise ValueError(f"payment {key}: run_date {payment.get('run_date')} must be a Thursday payment run")

    for key, event in events.items():
        if event.get("event_id") != key:
            raise ValueError(f"event {key}: event_id must equal the collection key {key}")


DATABASE_SCHEMA = [
    PortalAccount,
    ClaimNotice,
    ClaimHeaderVersion,
    DocumentRequest,
    DeterminationNotice,
    PaymentNotice,
    PortalEvent,
    BenefitsPortalState,
]


class EmployeePortal:
    """Harlow Foods' signed-in employee self-service portal."""

    def __init__(self, config: dict):
        self.config = BenefitsPortalState(**config)

    # ------------------------------------------------------------------
    # clock and lookup helpers
    # ------------------------------------------------------------------
    def _now(self) -> datetime:
        parsed = _parse_instant(self.config.current_time)
        if parsed is None:
            return datetime(2026, 7, 20, 14, 0, tzinfo=timezone.utc)
        return parsed

    def _now_local_iso(self) -> str:
        return _local_iso(self._now())

    def _live_claim(self, claim_reference: object) -> Optional[ClaimNotice]:
        if not isinstance(claim_reference, str):
            return None
        claim = self.config.claims.get(claim_reference)
        if claim is None or claim.standing != "ACTIVE":
            return None
        return claim

    def _archive_key(self, claim_reference: str) -> str:
        """Return a free archive key so a retired notice never collides with a live one."""
        index = 1
        key = f"{claim_reference}#W{index}"
        while key in self.config.archived_claims:
            index += 1
            key = f"{claim_reference}#W{index}"
        return key

    def _retired_history_exists(self, claim_reference: str) -> bool:
        """True when a withdrawn notice for this reference left adjudication evidence behind."""
        retired = [row for row in self.config.archived_claims.values() if row.claim_reference == claim_reference]
        if not retired:
            return False
        if any(row.claim_reference == claim_reference for row in self.config.document_requests.values()):
            return True
        if any(row.claim_reference == claim_reference for row in self.config.determinations.values()):
            return True
        if any(row.claim_reference == claim_reference for row in self.config.payments.values()):
            return True
        return False

    def _versions_for(self, claim_reference: str) -> List[ClaimHeaderVersion]:
        rows = [v for v in self.config.claim_versions.values() if v.claim_reference == claim_reference]
        rows.sort(key=lambda v: v.version_number)
        return rows

    def _current_header(self, claim: ClaimNotice) -> Optional[ClaimHeaderVersion]:
        return self.config.claim_versions.get(f"{claim.claim_reference}#{claim.current_claim_version}")

    def _requests_for(self, claim_reference: str) -> List[DocumentRequest]:
        rows = [r for r in self.config.document_requests.values() if r.claim_reference == claim_reference]
        rows.sort(key=lambda r: (_instant_key(r.requested_at), r.request_reference))
        return rows

    def _open_request(self, claim_reference: str) -> Optional[DocumentRequest]:
        open_rows = [r for r in self._requests_for(claim_reference) if r.status == "OPEN"]
        return open_rows[-1] if open_rows else None

    def _determination_versions(self, claim_reference: str) -> List[DeterminationNotice]:
        rows = [d for d in self.config.determinations.values() if d.claim_reference == claim_reference]
        rows.sort(key=lambda d: d.version_number)
        return rows

    def _current_determination(self, claim_reference: str) -> Optional[DeterminationNotice]:
        for row in self._determination_versions(claim_reference):
            if row.standing == "CURRENT":
                return row
        return None

    def _payments_for(self, claim_reference: str) -> List[PaymentNotice]:
        rows = [p for p in self.config.payments.values() if p.claim_reference == claim_reference]
        rows.sort(key=lambda p: (_instant_key(p.posted_at), p.payment_reference))
        return rows

    def _posted_payment(self, claim_reference: str) -> Optional[PaymentNotice]:
        posted = [p for p in self._payments_for(claim_reference) if p.standing == "POSTED"]
        return posted[-1] if posted else None

    def _append_event(
        self,
        claim_reference: str,
        event_type: str,
        subject_reference: str,
        occurred_at: str,
        reason_code: Optional[str],
        summary: str,
    ) -> PortalEvent:
        seq = max(1, int(self.config.event_seq))
        event_id = f"PEV-{seq:06d}"
        while event_id in self.config.events:
            seq += 1
            event_id = f"PEV-{seq:06d}"
        moment = _parse_instant(occurred_at) or self._now()
        event = PortalEvent(
            event_id=event_id,
            employee_number=self.config.account.employee_number,
            claim_reference=claim_reference,
            event_type=event_type,
            subject_reference=subject_reference,
            occurred_at=occurred_at,
            local_date=_local_date(moment).isoformat(),
            reason_code=reason_code,
            summary=summary,
        )
        self.config.events[event_id] = event
        self.config.event_seq = seq + 1
        return event

    # ---- serializers ----
    def _claim_view(self, claim: ClaimNotice) -> dict:
        header = self._current_header(claim)
        return {
            "claim_reference": claim.claim_reference,
            "employee_number": claim.employee_number,
            "plan_year": claim.plan_year,
            "plan_code": header.plan_code if header else None,
            "service_date": header.service_date if header else None,
            "provider_name": header.provider_name if header else None,
            "billed_amount_usd": header.billed_amount_usd if header else None,
            "service_type": header.service_type if header else None,
            "filed_at": claim.filed_at,
            "filing_deadline": claim.filing_deadline,
            "current_claim_version": claim.current_claim_version,
            "current_state": claim.current_state,
            "state_changed_at": claim.state_changed_at,
            "standing": claim.standing,
            "last_mirrored_at": claim.last_mirrored_at,
        }

    @staticmethod
    def _header_view(version: ClaimHeaderVersion) -> dict:
        return {
            "version_number": version.version_number,
            "source": version.source,
            "source_version_number": version.source_version_number,
            "supersedes_version": version.supersedes_version,
            "plan_year": version.plan_year,
            "plan_code": version.plan_code,
            "service_date": version.service_date,
            "provider_name": version.provider_name,
            "billed_amount_usd": version.billed_amount_usd,
            "service_type": version.service_type,
            "reason_code": version.reason_code,
            "recorded_at": version.recorded_at,
        }

    @staticmethod
    def _request_view(request: DocumentRequest) -> dict:
        return {
            "request_reference": request.request_reference,
            "claim_reference": request.claim_reference,
            "outstanding_documents": list(request.outstanding_documents),
            "documents_due_date": request.documents_due_date,
            "reason_code": request.reason_code,
            "requested_at": request.requested_at,
            "status": request.status,
            "closed_at": request.closed_at,
            "close_reason_code": request.close_reason_code,
            "superseded_by_request_reference": request.superseded_by_request_reference,
            "acknowledged_by_employee_at": request.acknowledged_by_employee_at,
        }

    def _determination_view(self, determination: DeterminationNotice, claim: ClaimNotice) -> dict:
        return {
            "determination_reference": determination.determination_reference,
            "version_number": determination.version_number,
            "claim_reference": determination.claim_reference,
            "claim_version_basis": determination.claim_version_basis,
            "outcome": determination.outcome,
            "approved_amount_usd": determination.approved_amount_usd,
            "employee_review_deadline": determination.employee_review_deadline,
            "issued_at": determination.issued_at,
            "mirrored_at": determination.mirrored_at,
            "standing": determination.standing,
            "supersedes_version": determination.supersedes_version,
            "supersession_reason_code": determination.supersession_reason_code,
            "basis_current": determination.claim_version_basis == claim.current_claim_version,
        }

    @staticmethod
    def _payment_view(payment: PaymentNotice) -> dict:
        return {
            "payment_reference": payment.payment_reference,
            "claim_reference": payment.claim_reference,
            "determination_reference": payment.determination_reference,
            "determination_version": payment.determination_version,
            "paid_amount_usd": payment.paid_amount_usd,
            "payment_date": payment.payment_date,
            "run_date": payment.run_date,
            "posted_at": payment.posted_at,
            "mirrored_at": payment.mirrored_at,
            "standing": payment.standing,
            "void_reason_code": payment.void_reason_code,
        }

    @staticmethod
    def _event_view(event: PortalEvent) -> dict:
        return {
            "event_id": event.event_id,
            "claim_reference": event.claim_reference,
            "event_type": event.event_type,
            "subject_reference": event.subject_reference,
            "occurred_at": event.occurred_at,
            "local_date": event.local_date,
            "reason_code": event.reason_code,
            "summary": event.summary,
        }

    # ---- shared validation helpers ----
    @staticmethod
    def _page_args(page: object, page_size: object) -> Optional[dict]:
        if isinstance(page, bool) or not isinstance(page, int) or page < 1:
            return _error("INVALID_PAGINATION", "page must be an integer of 1 or greater.", "page")
        if isinstance(page_size, bool) or not isinstance(page_size, int) or not (1 <= page_size <= 50):
            return _error("INVALID_PAGINATION", "page_size must be an integer between 1 and 50.", "page_size")
        return None

    @staticmethod
    def _slice(rows: List[dict], page: int, page_size: int) -> dict:
        total = len(rows)
        start = (page - 1) * page_size
        window = rows[start : start + page_size]
        return {
            "items": window,
            "page": page,
            "page_size": page_size,
            "total": total,
            "has_more": start + page_size < total,
        }

    # ---- shared header validation ----
    def _validate_header_facts(
        self,
        plan_year: object,
        plan_code: object,
        service_date: object,
        provider_name: object,
        billed_amount_usd: object,
        latest_service_date: Optional[date] = None,
    ):
        """Validate claim header facts shared by intake and correction paths."""
        if isinstance(plan_year, bool) or not isinstance(plan_year, int):
            return _error("INVALID_PLAN_YEAR", "plan_year must be an integer plan year.", "plan_year"), None
        if plan_year != PLAN_YEAR:
            return _error("INVALID_PLAN_YEAR", f"plan_year must be {PLAN_YEAR} for this portal view.", "plan_year"), None
        if not isinstance(plan_code, str) or plan_code not in PLAN_CODE_VALUES:
            return _error(
                "INVALID_PLAN_CODE",
                "plan_code must be one of MED-CHOICE, FSA-HLTH, FSA-DEP.",
                "plan_code",
            ), None
        parsed_service = _parse_calendar_date(service_date)
        if parsed_service is None or not (PLAN_YEAR_START <= parsed_service <= PLAN_YEAR_END):
            return _error(
                "INVALID_SERVICE_DATE",
                "service_date must be a YYYY-MM-DD calendar date inside plan year 2026-01-01 to 2026-12-31.",
                "service_date",
            ), None
        if latest_service_date is not None and parsed_service > latest_service_date:
            return _error(
                "INVALID_SERVICE_DATE",
                f"service_date may not be later than {latest_service_date.isoformat()}.",
                "service_date",
            ), None
        if not isinstance(provider_name, str) or not provider_name.strip():
            return _error("INVALID_PROVIDER", "provider_name must be a non-empty provider name.", "provider_name"), None
        amount = _money(billed_amount_usd)
        if amount is None or amount <= 0:
            return _error(
                "INVALID_AMOUNT",
                "billed_amount_usd must be a number greater than zero, recorded to the cent.",
                "billed_amount_usd",
            ), None
        return None, {
            "plan_year": plan_year,
            "plan_code": plan_code,
            "service_date": parsed_service.isoformat(),
            "provider_name": provider_name,
            "billed_amount_usd": float(amount),
        }

    # ---- agent tools ----
    @tool
    def get_my_profile(self) -> dict:
        """Return the signed-in employee and the scope every other call runs under.

        Takes no parameters: the account is the session, so no call can be pointed at
        another employee. Reads are not gated by staff office hours.

        Args:
            None.

        Returns:
            The employee_number, display_name, plan_year_scope, account_status and
            preferred_timezone, plus current_local_date and current_local_time derived
            from the portal clock in America/New_York.
        """
        account = self.config.account
        now = self._now()
        local = now.astimezone(LOCAL_TZ)
        return {
            "employee_number": account.employee_number,
            "display_name": account.display_name,
            "plan_year_scope": account.plan_year_scope,
            "account_status": account.account_status,
            "preferred_timezone": account.preferred_timezone,
            "current_local_date": local.date().isoformat(),
            "current_local_time": local.isoformat(),
        }

    @tool
    def list_my_claims(self, page: int = 1, page_size: int = 20) -> dict:
        """List the signed-in employee's live claims, newest filing first.

        Withdrawn notices are excluded. Each row carries the current claim header, the
        current state label with the instant it changed, the filing deadline, whether a
        document request is open with its due date, and the current determination and
        posted payment when those exist.

        Args:
            page: 1-based page number; defaults to 1.
            page_size: Rows per page, 1 to 50; defaults to 20.

        Returns:
            items (each with claim_reference, plan_code, service_date, provider_name,
            billed_amount_usd, current_state, state_changed_at, filing_deadline,
            has_open_document_request, open_document_request_due_date, determination,
            payment), plus page, page_size, total and has_more.
        """
        problem = self._page_args(page, page_size)
        if problem:
            return problem
        employee = self.config.account.employee_number
        claims = [
            c
            for c in self.config.claims.values()
            if c.standing == "ACTIVE" and c.employee_number == employee
        ]
        claims.sort(key=lambda c: (_instant_key(c.filed_at), c.claim_reference), reverse=True)
        rows: List[dict] = []
        for claim in claims:
            header = self._current_header(claim)
            open_request = self._open_request(claim.claim_reference)
            determination = self._current_determination(claim.claim_reference)
            payment = self._posted_payment(claim.claim_reference)
            rows.append(
                {
                    "claim_reference": claim.claim_reference,
                    "plan_code": header.plan_code if header else None,
                    "service_date": header.service_date if header else None,
                    "provider_name": header.provider_name if header else None,
                    "billed_amount_usd": header.billed_amount_usd if header else None,
                    "current_state": claim.current_state,
                    "state_changed_at": claim.state_changed_at,
                    "filing_deadline": claim.filing_deadline,
                    "has_open_document_request": open_request is not None,
                    "open_document_request_due_date": open_request.documents_due_date if open_request else None,
                    "determination": (
                        {
                            "determination_reference": determination.determination_reference,
                            "version_number": determination.version_number,
                            "outcome": determination.outcome,
                            "approved_amount_usd": determination.approved_amount_usd,
                            "employee_review_deadline": determination.employee_review_deadline,
                            "issued_at": determination.issued_at,
                            "standing": determination.standing,
                        }
                        if determination
                        else None
                    ),
                    "payment": (
                        {
                            "payment_reference": payment.payment_reference,
                            "paid_amount_usd": payment.paid_amount_usd,
                            "payment_date": payment.payment_date,
                            "run_date": payment.run_date,
                            "standing": payment.standing,
                        }
                        if payment
                        else None
                    ),
                }
            )
        return self._slice(rows, page, page_size)

    @tool
    def get_my_claim(self, claim_reference: str) -> dict:
        """Read one of the signed-in employee's claims in full, including its history.

        Returns the current header version with every earlier version, the state label
        with its change instant and filing deadline, the open document request (or null)
        with the request history, the CURRENT determination (or null) with all versions
        and their standing, and the POSTED payment (or null) with every payment including
        voided ones. A mirrored determination or payment never changes the state label.

        Args:
            claim_reference: Claim to read, taken from list_my_claims.

        Returns:
            claim, header_history (newest first), document_request, document_requests,
            determination, determination_history, payment and payments; or an error with
            code CLAIM_NOT_FOUND when no live claim with that reference is held.
        """
        if not isinstance(claim_reference, str):
            return _error("INVALID_ARGUMENT", "claim_reference must be a string.", "claim_reference")
        claim = self._live_claim(claim_reference)
        if claim is None or claim.employee_number != self.config.account.employee_number:
            return _error(
                "CLAIM_NOT_FOUND",
                f"No live claim with that reference is held for employee {self.config.account.employee_number}.",
                "claim_reference",
            )
        versions = self._versions_for(claim.claim_reference)
        versions.reverse()
        requests = self._requests_for(claim.claim_reference)
        open_request = self._open_request(claim.claim_reference)
        determinations = self._determination_versions(claim.claim_reference)
        current_determination = self._current_determination(claim.claim_reference)
        payments = self._payments_for(claim.claim_reference)
        posted_payment = self._posted_payment(claim.claim_reference)
        return {
            "claim": self._claim_view(claim),
            "header_history": [self._header_view(v) for v in versions],
            "document_request": self._request_view(open_request) if open_request else None,
            "document_requests": [self._request_view(r) for r in requests],
            "determination": (
                self._determination_view(current_determination, claim) if current_determination else None
            ),
            "determination_history": [self._determination_view(d, claim) for d in determinations],
            "payment": self._payment_view(posted_payment) if posted_payment else None,
            "payments": [self._payment_view(p) for p in payments],
        }

    @tool
    def get_reference_data(self) -> dict:
        """Return the closed vocabularies and plan constants this portal view uses.

        Static lookups only: no employee, claim, determination or payment record is
        included and no deadline for any claim is computed.

        Args:
            None.

        Returns:
            claim_states (code, label, meaning), plan_codes (code, label), the plan_year
            window, filing_window_days, payment_run_day, timezone and office_hours.
        """
        return {
            "claim_states": [dict(row) for row in CLAIM_STATES],
            "plan_codes": [dict(row) for row in PLAN_CODES],
            "plan_year": {"start_date": PLAN_YEAR_START.isoformat(), "end_date": PLAN_YEAR_END.isoformat()},
            "filing_window_days": 90,
            "payment_run_day": "THURSDAY",
            "timezone": self.config.account.preferred_timezone,
            "office_hours": {"open": "08:00", "close": "17:00", "days": "Monday-Friday"},
        }

    @tool
    def record_claim_notice(
        self,
        claim_reference: str,
        employee_number: str,
        plan_year: int,
        plan_code: str,
        service_date: DateStr,
        provider_name: str,
        billed_amount_usd: float,
        filed_at: DateTimeStr,
        filing_deadline: DateStr,
        service_type: Optional[str] = None,
    ) -> dict:
        """Mirror the claim ClaimDesk published at intake as the claimant's own case.

        Creates the notice at state RECEIVED with a fresh header version and a trail entry.
        Nothing is stored when any check fails: the notice must be for the signed-in
        employee, the reference must not already be held by a live notice, filed_at may
        not be later than the portal clock, the service date must fall inside plan year
        2026 and not after the filing date, and filing_deadline must not precede it.

        Args:
            claim_reference: Claim reference ClaimDesk published; the shared case key.
            employee_number: Employee the claim belongs to; must be "2481".
            plan_year: Plan year stated by ClaimDesk; 2026.
            plan_code: MED-CHOICE, FSA-HLTH or FSA-DEP.
            service_date: America/New_York service date, YYYY-MM-DD, within plan year 2026.
            provider_name: Provider named on the claim, as published.
            billed_amount_usd: Billed total in USD, greater than zero, stored to the cent.
            filed_at: Instant ClaimDesk recorded the filing, ISO 8601 with offset.
            filing_deadline: Last filing date published for this service date, YYYY-MM-DD.
            service_type: Category label published by ClaimDesk, e.g. URGENT_CARE; omit when not supplied.

        Returns:
            The created claim with its header version, RECEIVED label and
            last_mirrored_at; or an error such as EMPLOYEE_MISMATCH,
            DUPLICATE_CLAIM_REFERENCE (the reference is held live, or a withdrawn
            notice for it left documents, determinations or payments behind),
            INVALID_PLAN_CODE, INVALID_SERVICE_DATE, INVALID_AMOUNT, FUTURE_FILED_AT
            or FILING_DEADLINE_BEFORE_FILING.
        """
        if not isinstance(claim_reference, str) or not claim_reference.strip():
            return _error("INVALID_ARGUMENT", "claim_reference must be a non-empty string.", "claim_reference")
        if not isinstance(employee_number, str):
            return _error("INVALID_ARGUMENT", "employee_number must be a string.", "employee_number")
        if employee_number != self.config.account.employee_number:
            return _error(
                "EMPLOYEE_MISMATCH",
                f"Claim notice is for employee {employee_number}; this portal only mirrors claims for "
                f"employee {self.config.account.employee_number}.",
                "employee_number",
            )
        if claim_reference in self.config.claims:
            return _error(
                "DUPLICATE_CLAIM_REFERENCE",
                f"A live claim notice already holds reference {claim_reference}.",
                "claim_reference",
            )
        if self._retired_history_exists(claim_reference):
            return _error(
                "DUPLICATE_CLAIM_REFERENCE",
                f"Claim reference {claim_reference} belongs to a withdrawn notice that still holds document requests, "
                "determinations or payments; record the claim under a new reference.",
                "claim_reference",
            )
        filed_instant = _parse_instant(filed_at)
        if filed_instant is None:
            return _error("INVALID_FILED_AT", "filed_at must be an ISO 8601 instant with an offset.", "filed_at")
        if filed_instant > self._now():
            return _error("FUTURE_FILED_AT", "filed_at may not be later than the portal clock.", "filed_at")
        filed_local_date = _local_date(filed_instant)
        problem, facts = self._validate_header_facts(
            plan_year, plan_code, service_date, provider_name, billed_amount_usd, filed_local_date
        )
        if problem:
            return problem
        deadline = _parse_calendar_date(filing_deadline)
        if deadline is None:
            return _error("INVALID_FILING_DEADLINE", "filing_deadline must be a YYYY-MM-DD date.", "filing_deadline")
        if deadline < filed_local_date:
            return _error(
                "FILING_DEADLINE_BEFORE_FILING",
                f"filing_deadline {deadline.isoformat()} precedes the filing date {filed_local_date.isoformat()}.",
                "filing_deadline",
            )
        if service_type is not None and not isinstance(service_type, str):
            return _error("INVALID_SERVICE_TYPE", "service_type must be a string when supplied.", "service_type")

        now_local = self._now_local_iso()
        prior_versions = [v.version_number for v in self._versions_for(claim_reference)]
        start_version = (max(prior_versions) + 1) if prior_versions else 1
        claim = ClaimNotice(
            claim_reference=claim_reference,
            employee_number=employee_number,
            plan_year=plan_year,
            filed_at=filed_at,
            filing_deadline=deadline.isoformat(),
            current_claim_version=start_version,
            current_state="RECEIVED",
            state_changed_at=filed_at,
            last_mirrored_at=now_local,
            standing="ACTIVE",
            withdrawn_reason_code=None,
        )
        version = ClaimHeaderVersion(
            claim_reference=claim_reference,
            version_number=start_version,
            source="PEER",
            source_version_number=1,
            supersedes_version=None,
            plan_year=facts["plan_year"],
            plan_code=facts["plan_code"],
            service_date=facts["service_date"],
            provider_name=facts["provider_name"],
            billed_amount_usd=facts["billed_amount_usd"],
            service_type=service_type,
            reason_code=None,
            recorded_at=now_local,
        )
        self.config.claims[claim_reference] = claim
        self.config.claim_versions[f"{claim_reference}#{start_version}"] = version
        self._append_event(
            claim_reference,
            "CLAIM_MIRRORED",
            claim_reference,
            filed_at,
            None,
            f"Claim for the {facts['service_date']} visit to {facts['provider_name']} was recorded as "
            f"{CLAIM_STATE_LABELS['RECEIVED']}",
        )
        return self._claim_view(claim)

    @tool
    def record_claim_state(
        self,
        claim_reference: str,
        state: str,
        occurred_at: DateTimeStr,
        reason_code: Optional[str] = None,
    ) -> dict:
        """Mirror the state label ClaimDesk now publishes for a held claim.

        The label is copied exactly; the portal never derives a state from a mirrored
        determination or payment. occurred_at must be at or after the current label's
        change instant and not later than the portal clock.

        Args:
            claim_reference: Held claim whose label is changing.
            state: New label: RECEIVED, AWAITING-DOCS, IN-REVIEW, DETERMINED, PAID or RETURNED.
            occurred_at: Instant ClaimDesk published the label, ISO 8601 with offset.
            reason_code: Reason code ClaimDesk published with the change; omit when none.

        Returns:
            claim_reference, previous_state, current_state, state_changed_at, reason_code
            and last_mirrored_at; or an error such as CLAIM_NOT_FOUND, INVALID_STATE,
            STATE_UNCHANGED, OUT_OF_ORDER_EVENT or FUTURE_OCCURRED_AT.
        """
        if not isinstance(claim_reference, str):
            return _error("INVALID_ARGUMENT", "claim_reference must be a string.", "claim_reference")
        claim = self._live_claim(claim_reference)
        if claim is None:
            return _error(
                "CLAIM_NOT_FOUND",
                f"No live claim with reference {claim_reference} is held for this employee.",
                "claim_reference",
            )
        if not isinstance(state, str) or state not in CLAIM_STATE_CODES:
            return _error(
                "INVALID_STATE",
                "state must be one of RECEIVED, AWAITING-DOCS, IN-REVIEW, DETERMINED, PAID, RETURNED.",
                "state",
            )
        if state == claim.current_state:
            return _error(
                "STATE_UNCHANGED",
                f"The claim's current label is already {state}.",
                "state",
            )
        occurred = _parse_instant(occurred_at)
        if occurred is None:
            return _error("INVALID_OCCURRED_AT", "occurred_at must be an ISO 8601 instant with an offset.", "occurred_at")
        if occurred > self._now():
            return _error("FUTURE_OCCURRED_AT", "occurred_at may not be later than the portal clock.", "occurred_at")
        if occurred < _instant_key(claim.state_changed_at):
            return _error(
                "OUT_OF_ORDER_EVENT",
                f"occurred_at must be at or after the current label's change instant {claim.state_changed_at}.",
                "occurred_at",
            )
        if reason_code is not None and not isinstance(reason_code, str):
            return _error("INVALID_REASON_CODE", "reason_code must be a string when supplied.", "reason_code")

        previous = claim.current_state
        claim.current_state = state  # type: ignore[assignment]
        claim.state_changed_at = occurred_at
        claim.last_mirrored_at = self._now_local_iso()
        self._append_event(
            claim.claim_reference,
            "STATE_CHANGED",
            claim.claim_reference,
            occurred_at,
            reason_code,
            f"Claim state is now {CLAIM_STATE_LABELS[state]}",
        )
        return {
            "claim_reference": claim.claim_reference,
            "previous_state": previous,
            "current_state": claim.current_state,
            "state_changed_at": claim.state_changed_at,
            "reason_code": reason_code,
            "last_mirrored_at": claim.last_mirrored_at,
        }

    @tool
    def record_claim_header_version(
        self,
        claim_reference: str,
        source_version_number: int,
        plan_year: int,
        plan_code: str,
        service_date: DateStr,
        provider_name: str,
        billed_amount_usd: float,
        reason_code: str,
        recorded_at: DateTimeStr,
        service_type: Optional[str] = None,
    ) -> dict:
        """Mirror a corrected claim header ClaimDesk published as a new numbered version.

        The earlier version stays readable and the new one becomes current. Minting a
        version never edits a determination: a decision resting on the earlier header
        then reads basis_current false until ReviewDesk publishes a superseding one.

        Args:
            claim_reference: Held claim being corrected by ClaimDesk.
            source_version_number: ClaimDesk's version number, strictly increasing per claim.
            plan_year: Plan year of the corrected header; 2026.
            plan_code: MED-CHOICE, FSA-HLTH or FSA-DEP.
            service_date: Corrected service date, YYYY-MM-DD, within plan year 2026.
            provider_name: Corrected provider name.
            billed_amount_usd: Corrected billed total in USD, greater than zero.
            reason_code: Reason ClaimDesk published for the correction.
            recorded_at: Instant ClaimDesk published the corrected header, ISO 8601 with offset.
            service_type: Corrected category label; omit when not supplied.

        Returns:
            claim_reference, current_claim_version, supersedes_version, source,
            source_version_number, the corrected header facts, reason_code, recorded_at
            and affected_determination_basis_current; or an error such as
            CLAIM_NOT_FOUND, SOURCE_VERSION_NOT_INCREASING, UNCHANGED_HEADER or INVALID_AMOUNT.
        """
        if not isinstance(claim_reference, str):
            return _error("INVALID_ARGUMENT", "claim_reference must be a string.", "claim_reference")
        claim = self._live_claim(claim_reference)
        if claim is None:
            return _error(
                "CLAIM_NOT_FOUND",
                f"No live claim with reference {claim_reference} is held for this employee.",
                "claim_reference",
            )
        if isinstance(source_version_number, bool) or not isinstance(source_version_number, int):
            return _error("INVALID_SOURCE_VERSION", "source_version_number must be an integer.", "source_version_number")
        peer_numbers = [v.source_version_number for v in self._versions_for(claim.claim_reference) if v.source_version_number is not None]
        highest_peer = max(peer_numbers) if peer_numbers else 0
        if source_version_number <= highest_peer:
            return _error(
                "SOURCE_VERSION_NOT_INCREASING",
                f"source_version_number must be greater than the highest peer version already held ({highest_peer}).",
                "source_version_number",
            )
        recorded = _parse_instant(recorded_at)
        if recorded is None:
            return _error("INVALID_RECORDED_AT", "recorded_at must be an ISO 8601 instant with an offset.", "recorded_at")
        if recorded > self._now():
            return _error("FUTURE_RECORDED_AT", "recorded_at may not be later than the portal clock.", "recorded_at")
        if not isinstance(reason_code, str) or not reason_code.strip():
            return _error("MISSING_REASON_CODE", "reason_code is required for a corrected header.", "reason_code")
        problem, facts = self._validate_header_facts(
            plan_year, plan_code, service_date, provider_name, billed_amount_usd
        )
        if problem:
            return problem
        if service_type is not None and not isinstance(service_type, str):
            return _error("INVALID_SERVICE_TYPE", "service_type must be a string when supplied.", "service_type")
        current = self._current_header(claim)
        if current is not None and (
            current.plan_year == facts["plan_year"]
            and current.plan_code == facts["plan_code"]
            and current.service_date == facts["service_date"]
            and current.provider_name == facts["provider_name"]
            and _money(current.billed_amount_usd) == _money(facts["billed_amount_usd"])
            and current.service_type == service_type
        ):
            return _error("UNCHANGED_HEADER", "The corrected header facts match the current version.", "plan_code")

        previous_version = claim.current_claim_version
        new_version_number = previous_version + 1
        version = ClaimHeaderVersion(
            claim_reference=claim.claim_reference,
            version_number=new_version_number,
            source="PEER",
            source_version_number=source_version_number,
            supersedes_version=previous_version,
            plan_year=facts["plan_year"],
            plan_code=facts["plan_code"],
            service_date=facts["service_date"],
            provider_name=facts["provider_name"],
            billed_amount_usd=facts["billed_amount_usd"],
            service_type=service_type if service_type is not None else (current.service_type if current else None),
            reason_code=reason_code,
            recorded_at=recorded_at,
        )
        self.config.claim_versions[f"{claim.claim_reference}#{new_version_number}"] = version
        claim.current_claim_version = new_version_number
        claim.last_mirrored_at = self._now_local_iso()
        current_determination = self._current_determination(claim.claim_reference)
        basis_current = bool(current_determination and current_determination.claim_version_basis == new_version_number)
        self._append_event(
            claim.claim_reference,
            "HEADER_VERSION_MIRRORED",
            claim.claim_reference,
            recorded_at,
            reason_code,
            f"Claim header version {new_version_number} was recorded ({facts['provider_name']}, "
            f"billed USD {facts['billed_amount_usd']:.2f})",
        )
        return {
            "claim_reference": claim.claim_reference,
            "current_claim_version": new_version_number,
            "supersedes_version": previous_version,
            "source": version.source,
            "source_version_number": source_version_number,
            "plan_code": version.plan_code,
            "service_date": version.service_date,
            "provider_name": version.provider_name,
            "billed_amount_usd": version.billed_amount_usd,
            "reason_code": version.reason_code,
            "recorded_at": version.recorded_at,
            "affected_determination_basis_current": basis_current,
        }

    @tool
    def correct_claim_notice(
        self,
        claim_reference: str,
        reason_code: str,
        service_date: Optional[DateStr] = None,
        provider_name: Optional[str] = None,
        billed_amount_usd: Optional[float] = None,
    ) -> dict:
        """Repair a mistyped claim mirror inside the portal without forging a peer revision.

        Mints a new header version marked LOCAL_CORRECTION carrying no peer version
        number; fields omitted keep their current values. The earlier version stays
        readable and no determination is edited.

        Args:
            claim_reference: Live claim whose mirrored header is mistyped.
            reason_code: Why the mirror is being corrected, e.g. TRANSCRIPTION_ERROR; required.
            service_date: Corrected service date YYYY-MM-DD; omit to keep the current value.
            provider_name: Corrected provider name; omit to keep the current value.
            billed_amount_usd: Corrected billed total in USD, greater than zero; omit to keep the current value.

        Returns:
            claim_reference, current_claim_version, supersedes_version, source,
            source_version_number (null), the resulting header facts, reason_code and
            recorded_at; or an error such as CLAIM_NOT_FOUND, NO_CHANGE_REQUESTED,
            INVALID_SERVICE_DATE, INVALID_AMOUNT or MISSING_REASON_CODE.
        """
        if not isinstance(claim_reference, str):
            return _error("INVALID_ARGUMENT", "claim_reference must be a string.", "claim_reference")
        claim = self._live_claim(claim_reference)
        if claim is None:
            return _error(
                "CLAIM_NOT_FOUND",
                f"No live claim with reference {claim_reference} is held for this employee.",
                "claim_reference",
            )
        if not isinstance(reason_code, str) or not reason_code.strip():
            return _error("MISSING_REASON_CODE", "reason_code is required for a correction.", "reason_code")
        current = self._current_header(claim)
        if current is None:
            return _error("CLAIM_NOT_FOUND", "The claim has no current header version to correct.", "claim_reference")
        if service_date is None and provider_name is None and billed_amount_usd is None:
            return _error(
                "NO_CHANGE_REQUESTED",
                "Supply at least one of service_date, provider_name or billed_amount_usd to correct.",
                "service_date",
            )
        new_service = current.service_date if service_date is None else service_date
        new_provider = current.provider_name if provider_name is None else provider_name
        new_amount = current.billed_amount_usd if billed_amount_usd is None else billed_amount_usd
        filed_local_date = _local_date(_instant_key(claim.filed_at))
        problem, facts = self._validate_header_facts(
            current.plan_year, current.plan_code, new_service, new_provider, new_amount, filed_local_date
        )
        if problem:
            return problem
        if (
            facts["service_date"] == current.service_date
            and facts["provider_name"] == current.provider_name
            and _money(facts["billed_amount_usd"]) == _money(current.billed_amount_usd)
        ):
            return _error(
                "NO_CHANGE_REQUESTED",
                "The supplied values match the current header version; nothing would change.",
                "service_date",
            )

        now_local = self._now_local_iso()
        previous_version = claim.current_claim_version
        new_version_number = previous_version + 1
        version = ClaimHeaderVersion(
            claim_reference=claim.claim_reference,
            version_number=new_version_number,
            source="LOCAL_CORRECTION",
            source_version_number=None,
            supersedes_version=previous_version,
            plan_year=current.plan_year,
            plan_code=current.plan_code,
            service_date=facts["service_date"],
            provider_name=facts["provider_name"],
            billed_amount_usd=facts["billed_amount_usd"],
            service_type=current.service_type,
            reason_code=reason_code,
            recorded_at=now_local,
        )
        self.config.claim_versions[f"{claim.claim_reference}#{new_version_number}"] = version
        claim.current_claim_version = new_version_number
        claim.last_mirrored_at = now_local
        self._append_event(
            claim.claim_reference,
            "HEADER_CORRECTED",
            claim.claim_reference,
            now_local,
            reason_code,
            f"Claim header version {new_version_number} corrected the portal's own copy",
        )
        return {
            "claim_reference": claim.claim_reference,
            "current_claim_version": new_version_number,
            "supersedes_version": previous_version,
            "source": version.source,
            "source_version_number": None,
            "plan_code": version.plan_code,
            "service_date": version.service_date,
            "provider_name": version.provider_name,
            "billed_amount_usd": version.billed_amount_usd,
            "reason_code": version.reason_code,
            "recorded_at": version.recorded_at,
        }

    @tool
    def withdraw_claim_notice(self, claim_reference: str, reason_code: str, note: Optional[str] = None) -> dict:
        """Retire a claim mirror the portal should never have held.

        The notice leaves the live view while its trail stays readable through
        list_portal_events. The reference becomes reusable only when the retired notice
        left no document request, determination or payment behind; otherwise a notice
        citing it again is refused so retired evidence cannot resurface as current. A
        payment still POSTED on the claim must be voided first, because the portal never
        hides money received.

        Args:
            claim_reference: Live claim mirror to retire.
            reason_code: WRONG_EMPLOYEE, DUPLICATE_MIRROR or SOURCE_WITHDRAWN.
            note: Optional short explanation stored on the withdrawal trail entry.

        Returns:
            claim_reference, standing WITHDRAWN, withdrawn_reason_code, withdrawn_at and
            claim_reference_available_for_reuse; or an error such as CLAIM_NOT_FOUND,
            CLAIM_ALREADY_WITHDRAWN, INVALID_REASON_CODE or PAYMENT_STILL_POSTED.
        """
        if not isinstance(claim_reference, str):
            return _error("INVALID_ARGUMENT", "claim_reference must be a string.", "claim_reference")
        claim = self.config.claims.get(claim_reference)
        if claim is None:
            if any(row.claim_reference == claim_reference for row in self.config.archived_claims.values()):
                return _error(
                    "CLAIM_ALREADY_WITHDRAWN",
                    f"Claim notice {claim_reference} has already been withdrawn.",
                    "claim_reference",
                )
            return _error(
                "CLAIM_NOT_FOUND",
                f"No live claim with reference {claim_reference} is held for this employee.",
                "claim_reference",
            )
        if not isinstance(reason_code, str) or reason_code not in CLAIM_WITHDRAW_REASONS:
            return _error(
                "INVALID_REASON_CODE",
                "reason_code must be WRONG_EMPLOYEE, DUPLICATE_MIRROR or SOURCE_WITHDRAWN.",
                "reason_code",
            )
        if note is not None and not isinstance(note, str):
            return _error("INVALID_ARGUMENT", "note must be a string when supplied.", "note")
        if self._posted_payment(claim.claim_reference) is not None:
            return _error(
                "PAYMENT_STILL_POSTED",
                "Void the posted payment before withdrawing the claim notice.",
                "claim_reference",
            )
        now_local = self._now_local_iso()
        claim.standing = "WITHDRAWN"
        claim.withdrawn_reason_code = reason_code  # type: ignore[assignment]
        claim.last_mirrored_at = now_local
        self.config.archived_claims[self._archive_key(claim.claim_reference)] = claim
        del self.config.claims[claim.claim_reference]
        summary = f"Claim notice {claim.claim_reference} was withdrawn ({reason_code})"
        if note and note.strip():
            summary = f"{summary}: {note.strip()}"
        self._append_event(
            claim.claim_reference, "CLAIM_WITHDRAWN", claim.claim_reference, now_local, reason_code, summary
        )
        return {
            "claim_reference": claim.claim_reference,
            "standing": "WITHDRAWN",
            "withdrawn_reason_code": reason_code,
            "withdrawn_at": now_local,
            "claim_reference_available_for_reuse": not self._retired_history_exists(claim.claim_reference),
        }

    @tool
    def record_document_request(
        self,
        claim_reference: str,
        request_reference: str,
        outstanding_documents: List[str],
        documents_due_date: DateStr,
        reason_code: str,
        requested_at: DateTimeStr,
    ) -> dict:
        """Mirror the document request ClaimDesk published for a claim awaiting documents.

        The claim must be held, live and at AWAITING-DOCS. Any request still OPEN for the
        claim is closed as superseded. No amount is presented for an open request.

        Args:
            claim_reference: Held claim at AWAITING-DOCS.
            request_reference: Request identifier ClaimDesk published; unique.
            outstanding_documents: Items the coordinator named, at least one non-empty string.
            documents_due_date: Due date YYYY-MM-DD, supplied by ClaimDesk.
            reason_code: MISSING_PAGE, UNREADABLE_TOTAL, PROVIDER_MISMATCH, SERVICE_DATE_MISMATCH
                or BILLED_TOTAL_MISMATCH.
            requested_at: Instant ClaimDesk published the request, ISO 8601 with offset.

        Returns:
            The open request with request_reference, claim_reference,
            outstanding_documents, documents_due_date, reason_code, requested_at, status,
            close fields and acknowledgement; or an error such as CLAIM_NOT_FOUND,
            DUPLICATE_REQUEST_REFERENCE, CLAIM_NOT_AWAITING_DOCS, INVALID_DUE_DATE or EMPTY_DOCUMENT_LIST.
        """
        if not isinstance(claim_reference, str):
            return _error("INVALID_ARGUMENT", "claim_reference must be a string.", "claim_reference")
        claim = self._live_claim(claim_reference)
        if claim is None:
            return _error(
                "CLAIM_NOT_FOUND",
                f"No live claim with reference {claim_reference} is held for this employee.",
                "claim_reference",
            )
        if not isinstance(request_reference, str) or not request_reference.strip():
            return _error("INVALID_ARGUMENT", "request_reference must be a non-empty string.", "request_reference")
        if request_reference in self.config.document_requests:
            return _error(
                "DUPLICATE_REQUEST_REFERENCE",
                f"A document request already holds reference {request_reference}.",
                "request_reference",
            )
        if claim.current_state != "AWAITING-DOCS":
            return _error(
                "CLAIM_NOT_AWAITING_DOCS",
                f"Claim {claim.claim_reference} is at {claim.current_state}; a document request needs AWAITING-DOCS.",
                "claim_reference",
            )
        if not isinstance(outstanding_documents, list) or not outstanding_documents:
            return _error(
                "EMPTY_DOCUMENT_LIST",
                "outstanding_documents must list at least one document item.",
                "outstanding_documents",
            )
        items: List[str] = []
        for item in outstanding_documents:
            if not isinstance(item, str) or not item.strip():
                return _error(
                    "EMPTY_DOCUMENT_LIST",
                    "Each outstanding document item must be a non-empty string.",
                    "outstanding_documents",
                )
            items.append(item)
        if not isinstance(reason_code, str) or reason_code not in DOC_REQUEST_REASONS:
            return _error(
                "INVALID_REASON_CODE",
                "reason_code must be MISSING_PAGE, UNREADABLE_TOTAL, PROVIDER_MISMATCH, "
                "SERVICE_DATE_MISMATCH or BILLED_TOTAL_MISMATCH.",
                "reason_code",
            )
        requested = _parse_instant(requested_at)
        if requested is None:
            return _error("INVALID_REQUESTED_AT", "requested_at must be an ISO 8601 instant with an offset.", "requested_at")
        if requested > self._now():
            return _error("FUTURE_REQUESTED_AT", "requested_at may not be later than the portal clock.", "requested_at")
        if requested < _instant_key(claim.filed_at):
            return _error(
                "OUT_OF_ORDER_EVENT",
                f"requested_at may not precede the claim's filing instant {claim.filed_at}.",
                "requested_at",
            )
        due = _parse_calendar_date(documents_due_date)
        if due is None:
            return _error("INVALID_DUE_DATE", "documents_due_date must be a YYYY-MM-DD date.", "documents_due_date")
        if due < _local_date(requested):
            return _error(
                "INVALID_DUE_DATE",
                f"documents_due_date may not precede the request date {_local_date(requested).isoformat()}.",
                "documents_due_date",
            )
        filing_deadline = _parse_calendar_date(claim.filing_deadline)
        if filing_deadline is not None and due > filing_deadline:
            return _error(
                "DUE_DATE_AFTER_FILING_DEADLINE",
                f"documents_due_date may not be after the filing deadline {claim.filing_deadline}.",
                "documents_due_date",
            )

        now_local = self._now_local_iso()
        previous_open = self._open_request(claim.claim_reference)
        if previous_open is not None:
            previous_open.status = "CLOSED"
            previous_open.closed_at = now_local
            previous_open.close_reason_code = "superseded"
            previous_open.superseded_by_request_reference = request_reference
            self._append_event(
                claim.claim_reference,
                "DOCUMENT_REQUEST_CLOSED",
                previous_open.request_reference,
                now_local,
                "superseded",
                f"Document request {previous_open.request_reference} was replaced by {request_reference}",
            )
        request = DocumentRequest(
            request_reference=request_reference,
            claim_reference=claim.claim_reference,
            outstanding_documents=items,
            documents_due_date=due.isoformat(),
            reason_code=reason_code,  # type: ignore[arg-type]
            requested_at=requested_at,
            status="OPEN",
            closed_at=None,
            close_reason_code=None,
            superseded_by_request_reference=None,
            acknowledged_by_employee_at=None,
        )
        self.config.document_requests[request_reference] = request
        claim.last_mirrored_at = now_local
        self._append_event(
            claim.claim_reference,
            "DOCUMENT_REQUEST_OPENED",
            request_reference,
            requested_at,
            reason_code,
            f"Documents needed for claim {claim.claim_reference} by {due.isoformat()}",
        )
        view = self._request_view(request)
        view["supersedes_request_reference"] = previous_open.request_reference if previous_open else None
        return view

    @tool
    def close_document_request(self, request_reference: str, close_reason_code: str, closed_at: DateTimeStr) -> dict:
        """Close an open document request once ClaimDesk reports it satisfied or withdrawn.

        Closing a request never changes the claim's state label; ClaimDesk publishes the
        next label through record_claim_state. The request keeps its due date and close
        reason in the claim's history.

        Args:
            request_reference: Open request to close, from get_my_claim.
            close_reason_code: satisfied or withdrawn.
            closed_at: Instant ClaimDesk closed the request, ISO 8601 with offset.

        Returns:
            request_reference, claim_reference, status CLOSED, documents_due_date,
            close_reason_code, closed_at and claim_current_state; or an error such as
            REQUEST_NOT_FOUND, REQUEST_ALREADY_CLOSED, INVALID_CLOSE_REASON,
            OUT_OF_ORDER_EVENT or FUTURE_CLOSED_AT.
        """
        if not isinstance(request_reference, str):
            return _error("INVALID_ARGUMENT", "request_reference must be a string.", "request_reference")
        request = self.config.document_requests.get(request_reference)
        if request is None:
            return _error("REQUEST_NOT_FOUND", f"No document request with reference {request_reference} is held.", "request_reference")
        claim = self.config.claims.get(request.claim_reference)
        if claim is None:
            return _error("REQUEST_NOT_FOUND", f"No live claim with reference {request.claim_reference} is held.", "request_reference")
        if request.status == "CLOSED":
            return _error(
                "REQUEST_ALREADY_CLOSED",
                f"Document request {request_reference} is already closed.",
                "request_reference",
            )
        if not isinstance(close_reason_code, str) or close_reason_code not in ("satisfied", "withdrawn"):
            return _error("INVALID_CLOSE_REASON", "close_reason_code must be satisfied or withdrawn.", "close_reason_code")
        closed = _parse_instant(closed_at)
        if closed is None:
            return _error("INVALID_CLOSED_AT", "closed_at must be an ISO 8601 instant with an offset.", "closed_at")
        if closed > self._now():
            return _error("FUTURE_CLOSED_AT", "closed_at may not be later than the portal clock.", "closed_at")
        if closed < _instant_key(request.requested_at):
            return _error(
                "OUT_OF_ORDER_EVENT",
                f"closed_at may not precede the request instant {request.requested_at}.",
                "closed_at",
            )
        request.status = "CLOSED"
        request.closed_at = closed_at
        request.close_reason_code = close_reason_code  # type: ignore[assignment]
        claim.last_mirrored_at = self._now_local_iso()
        self._append_event(
            claim.claim_reference,
            "DOCUMENT_REQUEST_CLOSED",
            request.request_reference,
            closed_at,
            close_reason_code,
            f"Document request {request.request_reference} was closed ({close_reason_code})",
        )
        return {
            "request_reference": request.request_reference,
            "claim_reference": request.claim_reference,
            "status": request.status,
            "documents_due_date": request.documents_due_date,
            "close_reason_code": request.close_reason_code,
            "closed_at": request.closed_at,
            "claim_current_state": claim.current_state,
        }

    @tool
    def acknowledge_document_request(self, request_reference: str) -> dict:
        """Let the claimant mark an open document request as seen.

        This changes no claim, determination or payment fact: the due date, the items,
        the state label and any amount are untouched.

        Args:
            request_reference: Open request the claimant has read, from get_my_claim.

        Returns:
            request_reference, status, documents_due_date and
            acknowledged_by_employee_at; or an error such as REQUEST_NOT_FOUND,
            REQUEST_NOT_OPEN or ALREADY_ACKNOWLEDGED.
        """
        if not isinstance(request_reference, str):
            return _error("INVALID_ARGUMENT", "request_reference must be a string.", "request_reference")
        request = self.config.document_requests.get(request_reference)
        if request is None:
            return _error("REQUEST_NOT_FOUND", f"No document request with reference {request_reference} is held.", "request_reference")
        if self.config.claims.get(request.claim_reference) is None:
            return _error("REQUEST_NOT_FOUND", f"No live claim with reference {request.claim_reference} is held.", "request_reference")
        if request.status != "OPEN":
            return _error("REQUEST_NOT_OPEN", f"Document request {request_reference} is not open.", "request_reference")
        if request.acknowledged_by_employee_at is not None:
            return _error(
                "ALREADY_ACKNOWLEDGED",
                f"Document request {request_reference} was already acknowledged.",
                "request_reference",
            )
        now_local = self._now_local_iso()
        request.acknowledged_by_employee_at = now_local
        self._append_event(
            request.claim_reference,
            "DOCUMENT_REQUEST_ACKNOWLEDGED",
            request.request_reference,
            now_local,
            None,
            f"Document request {request.request_reference} was marked as seen",
        )
        return {
            "request_reference": request.request_reference,
            "status": request.status,
            "documents_due_date": request.documents_due_date,
            "acknowledged_by_employee_at": request.acknowledged_by_employee_at,
        }

    @tool
    def record_determination_notice(
        self,
        claim_reference: str,
        determination_reference: str,
        version_number: int,
        claim_version_basis: int,
        outcome: str,
        approved_amount_usd: float,
        employee_review_deadline: DateStr,
        issued_at: DateTimeStr,
        supersedes_version: Optional[int] = None,
        supersession_reason_code: Optional[str] = None,
    ) -> dict:
        """Mirror the numbered determination the reviewer issued for a held claim.

        Version 1 needs no predecessor; a later version must equal the current version
        plus one, name the current version it supersedes and carry a supersession reason.
        The earlier version stays readable as SUPERSEDED. A mirrored determination never
        changes the claim's state label.

        Args:
            claim_reference: Held live claim the determination decides.
            determination_reference: Numbered determination; the same value for every version.
            version_number: Version of the determination, starting at 1 and increasing by one.
            claim_version_basis: version_number of the claim header the decision rests on.
            outcome: Outcome label exactly as ReviewDesk supplied it.
            approved_amount_usd: Approved USD payout to the cent, zero or greater.
            employee_review_deadline: Last date to ask for a review, YYYY-MM-DD, supplied by ReviewDesk.
            issued_at: Instant the reviewer issued this version, ISO 8601 with offset.
            supersedes_version: version_number this version replaces; omit for version 1.
            supersession_reason_code: Why the earlier version is replaced; required from version 2.

        Returns:
            determination_reference, version_number, claim_reference, claim_version_basis,
            outcome, approved_amount_usd, employee_review_deadline, issued_at, standing,
            supersedes_version, supersession_reason_code and mirrored_at; or an error such
            as CLAIM_NOT_FOUND, DETERMINATION_ALREADY_EXISTS, VERSION_NOT_NEXT,
            SUPERSEDES_VERSION_MISMATCH, UNKNOWN_CLAIM_VERSION_BASIS or INVALID_AMOUNT.
        """
        if not isinstance(claim_reference, str):
            return _error("INVALID_ARGUMENT", "claim_reference must be a string.", "claim_reference")
        claim = self._live_claim(claim_reference)
        if claim is None:
            return _error(
                "CLAIM_NOT_FOUND",
                f"No live claim with reference {claim_reference} is held for this employee.",
                "claim_reference",
            )
        if not isinstance(determination_reference, str) or not determination_reference.strip():
            return _error(
                "INVALID_ARGUMENT", "determination_reference must be a non-empty string.", "determination_reference"
            )
        if isinstance(version_number, bool) or not isinstance(version_number, int) or version_number < 1:
            return _error("INVALID_VERSION", "version_number must be an integer of 1 or greater.", "version_number")
        held_version = self.config.determinations.get(f"{determination_reference}#{version_number}")
        if held_version is not None and held_version.claim_reference != claim.claim_reference:
            return _error(
                "DETERMINATION_ALREADY_EXISTS",
                f"Determination {determination_reference} version {version_number} is already held for another claim.",
                "determination_reference",
            )
        if isinstance(claim_version_basis, bool) or not isinstance(claim_version_basis, int):
            return _error("INVALID_ARGUMENT", "claim_version_basis must be an integer version number.", "claim_version_basis")
        if not isinstance(outcome, str) or not outcome.strip():
            return _error("INVALID_OUTCOME", "outcome must be the non-empty label ReviewDesk supplied.", "outcome")
        amount = _money(approved_amount_usd)
        if amount is None or amount < 0:
            return _error(
                "INVALID_AMOUNT",
                "approved_amount_usd must be a number of zero or greater, recorded to the cent.",
                "approved_amount_usd",
            )
        deadline = _parse_calendar_date(employee_review_deadline)
        if deadline is None:
            return _error(
                "INVALID_REVIEW_DEADLINE", "employee_review_deadline must be a YYYY-MM-DD date.", "employee_review_deadline"
            )
        issued = _parse_instant(issued_at)
        if issued is None:
            return _error("INVALID_ISSUED_AT", "issued_at must be an ISO 8601 instant with an offset.", "issued_at")
        if issued > self._now():
            return _error("FUTURE_ISSUED_AT", "issued_at may not be later than the portal clock.", "issued_at")
        if issued < _instant_key(claim.filed_at):
            return _error(
                "OUT_OF_ORDER_EVENT",
                f"issued_at may not precede the claim's filing instant {claim.filed_at}.",
                "issued_at",
            )
        if deadline < _local_date(issued):
            return _error(
                "INVALID_REVIEW_DEADLINE",
                f"employee_review_deadline may not precede the issue date {_local_date(issued).isoformat()}.",
                "employee_review_deadline",
            )
        basis_version = self.config.claim_versions.get(f"{claim.claim_reference}#{claim_version_basis}")
        if basis_version is None:
            return _error(
                "UNKNOWN_CLAIM_VERSION_BASIS",
                f"Claim header version {claim_version_basis} is not held for claim {claim.claim_reference}.",
                "claim_version_basis",
            )
        if _instant_key(basis_version.recorded_at) > issued:
            return _error(
                "OUT_OF_ORDER_EVENT",
                f"issued_at may not precede the cited header version's recorded_at {basis_version.recorded_at}.",
                "issued_at",
            )
        if supersession_reason_code is not None and not isinstance(supersession_reason_code, str):
            return _error(
                "MISSING_SUPERSESSION_REASON",
                "supersession_reason_code must be a string when supplied.",
                "supersession_reason_code",
            )

        chain = [
            d for d in self._determination_versions(claim.claim_reference) if d.determination_reference == determination_reference
        ]
        if not chain:
            if version_number != 1:
                return _error(
                    "DETERMINATION_NOT_FOUND",
                    f"No determination chain {determination_reference} is held; a first version must be 1.",
                    "version_number",
                )
            other = self._determination_versions(claim.claim_reference)
            if other:
                return _error(
                    "DETERMINATION_ALREADY_EXISTS",
                    f"Claim {claim.claim_reference} already has determination {other[0].determination_reference}.",
                    "determination_reference",
                )
            if supersedes_version is not None:
                return _error(
                    "SUPERSEDES_VERSION_MISMATCH",
                    "Version 1 of a determination does not supersede anything; omit supersedes_version.",
                    "supersedes_version",
                )
            previous = None
        else:
            latest = chain[-1]
            if version_number == 1:
                return _error(
                    "DETERMINATION_ALREADY_EXISTS",
                    f"Determination {determination_reference} is already held for claim {claim.claim_reference} at "
                    f"version {latest.version_number}; a replacement must be version {latest.version_number + 1}.",
                    "determination_reference",
                )
            expected = latest.version_number + 1
            if version_number != expected:
                return _error(
                    "VERSION_NOT_NEXT",
                    f"version_number must be {expected}, the next version of {determination_reference}.",
                    "version_number",
                )
            if supersedes_version != latest.version_number:
                return _error(
                    "SUPERSEDES_VERSION_MISMATCH",
                    f"supersedes_version must name the current version {latest.version_number}.",
                    "supersedes_version",
                )
            if latest.standing == "SUPERSEDED":
                return _error(
                    "DETERMINATION_NOT_CURRENT",
                    f"Version {latest.version_number} is SUPERSEDED; a new version must supersede the latest one.",
                    "determination_reference",
                )
            if not isinstance(supersession_reason_code, str) or not supersession_reason_code.strip():
                return _error(
                    "MISSING_SUPERSESSION_REASON",
                    "supersession_reason_code is required from version 2 onward.",
                    "supersession_reason_code",
                )
            previous = latest

        now_local = self._now_local_iso()
        determination = DeterminationNotice(
            determination_reference=determination_reference,
            version_number=version_number,
            claim_reference=claim.claim_reference,
            claim_version_basis=claim_version_basis,
            outcome=outcome,
            approved_amount_usd=float(amount),
            employee_review_deadline=deadline.isoformat(),
            issued_at=issued_at,
            mirrored_at=now_local,
            standing="CURRENT",
            supersedes_version=supersedes_version,
            supersession_reason_code=None,
        )
        if previous is not None:
            previous.standing = "SUPERSEDED"
            previous.supersession_reason_code = supersession_reason_code
            self._append_event(
                claim.claim_reference,
                "DETERMINATION_SUPERSEDED",
                previous.determination_reference,
                issued_at,
                supersession_reason_code,
                f"Determination {previous.determination_reference} version {previous.version_number} was superseded",
            )
        self.config.determinations[f"{determination_reference}#{version_number}"] = determination
        claim.last_mirrored_at = now_local
        self._append_event(
            claim.claim_reference,
            "DETERMINATION_RECORDED",
            determination_reference,
            issued_at,
            None,
            f"Determination {determination_reference} version {version_number} was recorded "
            f"({outcome}, USD {float(amount):.2f} approved)",
        )
        return self._determination_view(determination, claim)

    @tool
    def withdraw_determination_notice(
        self,
        determination_reference: str,
        version_number: int,
        reason_code: str,
        withdrawn_at: DateTimeStr,
    ) -> dict:
        """Mirror ReviewDesk withdrawing the current determination version.

        The withdrawn version stays readable in determination_history, while
        get_my_claim presents no payable amount or review deadline as the office's
        decision. A later, higher-numbered version may still supersede the withdrawn one.

        Args:
            determination_reference: Determination chain to withdraw.
            version_number: Version being withdrawn; must be the CURRENT version.
            reason_code: Why ReviewDesk withdrew it, e.g. RECONCILIATION_ERROR.
            withdrawn_at: Instant ReviewDesk withdrew it, ISO 8601 with offset.

        Returns:
            determination_reference, version_number, standing WITHDRAWN,
            supersession_reason_code, withdrawn_at and claim_current_state; or an error
            such as DETERMINATION_NOT_FOUND, DETERMINATION_NOT_CURRENT,
            MISSING_REASON_CODE or FUTURE_WITHDRAWN_AT.
        """
        if not isinstance(determination_reference, str):
            return _error("INVALID_ARGUMENT", "determination_reference must be a string.", "determination_reference")
        if isinstance(version_number, bool) or not isinstance(version_number, int):
            return _error("INVALID_VERSION", "version_number must be an integer.", "version_number")
        determination = self.config.determinations.get(f"{determination_reference}#{version_number}")
        if determination is None:
            return _error(
                "DETERMINATION_NOT_FOUND",
                f"No determination {determination_reference} version {version_number} is held.",
                "determination_reference",
            )
        claim = self._live_claim(determination.claim_reference)
        if claim is None:
            return _error(
                "DETERMINATION_NOT_FOUND",
                f"Claim {determination.claim_reference} is not held as a live claim.",
                "determination_reference",
            )
        if determination.standing != "CURRENT":
            return _error(
                "DETERMINATION_NOT_CURRENT",
                f"Version {version_number} is {determination.standing}, not CURRENT.",
                "version_number",
            )
        if not isinstance(reason_code, str) or not reason_code.strip():
            return _error("MISSING_REASON_CODE", "reason_code is required to withdraw a determination.", "reason_code")
        withdrawn = _parse_instant(withdrawn_at)
        if withdrawn is None:
            return _error("INVALID_WITHDRAWN_AT", "withdrawn_at must be an ISO 8601 instant with an offset.", "withdrawn_at")
        if withdrawn > self._now():
            return _error("FUTURE_WITHDRAWN_AT", "withdrawn_at may not be later than the portal clock.", "withdrawn_at")
        if withdrawn < _instant_key(determination.issued_at):
            return _error(
                "OUT_OF_ORDER_EVENT",
                f"withdrawn_at may not precede the version's issued_at {determination.issued_at}.",
                "withdrawn_at",
            )
        determination.standing = "WITHDRAWN"
        determination.supersession_reason_code = reason_code
        claim.last_mirrored_at = self._now_local_iso()
        self._append_event(
            claim.claim_reference,
            "DETERMINATION_WITHDRAWN",
            determination_reference,
            withdrawn_at,
            reason_code,
            f"Determination {determination_reference} version {version_number} was withdrawn ({reason_code})",
        )
        return {
            "determination_reference": determination.determination_reference,
            "version_number": determination.version_number,
            "standing": determination.standing,
            "supersession_reason_code": determination.supersession_reason_code,
            "withdrawn_at": withdrawn_at,
            "claim_current_state": claim.current_state,
        }

    @tool
    def record_payment_notice(
        self,
        payment_reference: str,
        claim_reference: str,
        determination_reference: str,
        determination_version: int,
        paid_amount_usd: float,
        payment_date: DateStr,
        run_date: DateStr,
        posted_at: DateTimeStr,
    ) -> dict:
        """Mirror the accountant's posted reimbursement against the live determination version.

        The payment must cite the claim's CURRENT determination version and exactly that
        version's approved amount. payment_date must equal run_date, which must be a
        Thursday payment-run date not earlier than the decision's issue date. The mirrored
        payment never changes the claim's state label.

        Args:
            payment_reference: Accountant's payment reference; unique for good, even after a void.
            claim_reference: Held live claim being reimbursed.
            determination_reference: Determination chain the payment is paid against.
            determination_version: Version paid; must be the CURRENT version of that chain.
            paid_amount_usd: USD posted to the cent; must equal that version's approved amount.
            payment_date: America/New_York payment date YYYY-MM-DD; must equal run_date.
            run_date: Thursday payment-run date YYYY-MM-DD, not earlier than the issue date.
            posted_at: Instant the accountant posted the payment, ISO 8601 with offset.

        Returns:
            payment_reference, claim_reference, determination_reference,
            determination_version, paid_amount_usd, payment_date, run_date, posted_at,
            standing and void_reason_code; or an error such as CLAIM_NOT_FOUND,
            DETERMINATION_NOT_FOUND, DETERMINATION_SUPERSEDED, AMOUNT_MISMATCH,
            PAYMENT_ALREADY_POSTED, DUPLICATE_PAYMENT_REFERENCE, PAYMENT_DATE_MISMATCH
            or NOT_A_PAYMENT_RUN_DAY.
        """
        if not isinstance(payment_reference, str) or not payment_reference.strip():
            return _error("INVALID_ARGUMENT", "payment_reference must be a non-empty string.", "payment_reference")
        if not isinstance(claim_reference, str):
            return _error("INVALID_ARGUMENT", "claim_reference must be a string.", "claim_reference")
        claim = self._live_claim(claim_reference)
        if claim is None:
            return _error(
                "CLAIM_NOT_FOUND",
                f"No live claim with reference {claim_reference} is held for this employee.",
                "claim_reference",
            )
        if not isinstance(determination_reference, str):
            return _error("INVALID_ARGUMENT", "determination_reference must be a string.", "determination_reference")
        if isinstance(determination_version, bool) or not isinstance(determination_version, int):
            return _error("INVALID_VERSION", "determination_version must be an integer.", "determination_version")
        determination = self.config.determinations.get(f"{determination_reference}#{determination_version}")
        if determination is None or determination.claim_reference != claim.claim_reference:
            return _error(
                "DETERMINATION_NOT_FOUND",
                f"Determination {determination_reference} version {determination_version} is not held for claim "
                f"{claim.claim_reference}.",
                "determination_reference",
            )
        if determination.standing != "CURRENT":
            return _error(
                "DETERMINATION_SUPERSEDED",
                f"Determination {determination_reference} version {determination_version} is "
                f"{determination.standing}; mirror the current version before paying it.",
                "determination_version",
            )
        amount = _money(paid_amount_usd)
        if amount is None or amount < 0:
            return _error("INVALID_AMOUNT", "paid_amount_usd must be a number of zero or greater.", "paid_amount_usd")
        if amount != _money(determination.approved_amount_usd):
            return _error(
                "AMOUNT_MISMATCH",
                f"paid_amount_usd must equal the approved amount {determination.approved_amount_usd:.2f} of "
                f"determination {determination_reference} version {determination_version}.",
                "paid_amount_usd",
            )
        if payment_reference in self.config.payments:
            return _error(
                "DUPLICATE_PAYMENT_REFERENCE",
                f"Payment reference {payment_reference} is already recorded and stays unusable, even after a void.",
                "payment_reference",
            )
        for existing in self.config.payments.values():
            if (
                existing.claim_reference == claim.claim_reference
                and existing.determination_reference == determination_reference
                and existing.determination_version == determination_version
                and existing.standing == "POSTED"
            ):
                return _error(
                    "PAYMENT_ALREADY_POSTED",
                    f"A posted payment {existing.payment_reference} already covers determination "
                    f"{determination_reference} version {determination_version}.",
                    "determination_version",
                )
        paid_date = _parse_calendar_date(payment_date)
        if paid_date is None:
            return _error("INVALID_PAYMENT_DATE", "payment_date must be a YYYY-MM-DD date.", "payment_date")
        run = _parse_calendar_date(run_date)
        if run is None:
            return _error("INVALID_RUN_DATE", "run_date must be a YYYY-MM-DD date.", "run_date")
        if paid_date != run:
            return _error(
                "PAYMENT_DATE_MISMATCH",
                f"payment_date {paid_date.isoformat()} must equal run_date {run.isoformat()}.",
                "payment_date",
            )
        if run.weekday() != 3:
            return _error(
                "NOT_A_PAYMENT_RUN_DAY",
                f"run_date {run.isoformat()} is not a Thursday payment-run date.",
                "run_date",
            )
        issued_local = _local_date(_instant_key(determination.issued_at))
        if run < issued_local:
            return _error(
                "OUT_OF_ORDER_EVENT",
                f"run_date may not precede the decision's issue date {issued_local.isoformat()}.",
                "run_date",
            )
        posted = _parse_instant(posted_at)
        if posted is None:
            return _error("INVALID_POSTED_AT", "posted_at must be an ISO 8601 instant with an offset.", "posted_at")
        if posted > self._now():
            return _error("FUTURE_POSTED_AT", "posted_at may not be later than the portal clock.", "posted_at")
        if posted < _instant_key(determination.issued_at):
            return _error(
                "OUT_OF_ORDER_EVENT",
                f"posted_at may not precede the determination's issued_at {determination.issued_at}.",
                "posted_at",
            )

        now_local = self._now_local_iso()
        payment = PaymentNotice(
            payment_reference=payment_reference,
            claim_reference=claim.claim_reference,
            determination_reference=determination_reference,
            determination_version=determination_version,
            paid_amount_usd=float(amount),
            payment_date=paid_date.isoformat(),
            run_date=run.isoformat(),
            posted_at=posted_at,
            mirrored_at=now_local,
            standing="POSTED",
            void_reason_code=None,
        )
        self.config.payments[payment_reference] = payment
        claim.last_mirrored_at = now_local
        self._append_event(
            claim.claim_reference,
            "PAYMENT_RECORDED",
            payment_reference,
            posted_at,
            None,
            f"Reimbursement of USD {float(amount):.2f} was posted for {paid_date.isoformat()}",
        )
        return self._payment_view(payment)

    @tool
    def void_payment_notice(self, payment_reference: str, reason_code: str, voided_at: DateTimeStr) -> dict:
        """Mirror the accountant voiding a posted reimbursement.

        The reference, amount, dates and determination version stay unchanged and the
        reference is never reusable, but the payment no longer reads as money received.
        The claim's state label is untouched, and a corrected payment for the same
        determination version may be recorded under a new reference.

        Args:
            payment_reference: Posted payment to void, from get_my_claim.
            reason_code: POSTING_ERROR, DUPLICATE_PAYMENT or PAYMENT_RETURNED.
            voided_at: Instant the accountant voided the payment, ISO 8601 with offset.

        Returns:
            payment_reference, claim_reference, determination_reference,
            determination_version, paid_amount_usd, payment_date, standing VOIDED,
            void_reason_code, voided_at and reference_reusable false; or an error such as
            PAYMENT_NOT_FOUND, PAYMENT_ALREADY_VOIDED, INVALID_REASON_CODE or FUTURE_VOIDED_AT.
        """
        if not isinstance(payment_reference, str):
            return _error("INVALID_ARGUMENT", "payment_reference must be a string.", "payment_reference")
        payment = self.config.payments.get(payment_reference)
        if payment is None:
            return _error("PAYMENT_NOT_FOUND", f"No payment with reference {payment_reference} is held.", "payment_reference")
        if payment.standing == "VOIDED":
            return _error("PAYMENT_ALREADY_VOIDED", f"Payment {payment_reference} is already voided.", "payment_reference")
        if not isinstance(reason_code, str) or reason_code not in PAYMENT_VOID_REASONS:
            return _error(
                "INVALID_REASON_CODE",
                "reason_code must be POSTING_ERROR, DUPLICATE_PAYMENT or PAYMENT_RETURNED.",
                "reason_code",
            )
        voided = _parse_instant(voided_at)
        if voided is None:
            return _error("INVALID_VOIDED_AT", "voided_at must be an ISO 8601 instant with an offset.", "voided_at")
        if voided > self._now():
            return _error("FUTURE_VOIDED_AT", "voided_at may not be later than the portal clock.", "voided_at")
        if voided < _instant_key(payment.posted_at):
            return _error(
                "OUT_OF_ORDER_EVENT",
                f"voided_at may not precede the payment's posted_at {payment.posted_at}.",
                "voided_at",
            )
        payment.standing = "VOIDED"
        payment.void_reason_code = reason_code  # type: ignore[assignment]
        claim = self.config.claims.get(payment.claim_reference)
        if claim is not None:
            claim.last_mirrored_at = self._now_local_iso()
        self._append_event(
            payment.claim_reference,
            "PAYMENT_VOIDED",
            payment.payment_reference,
            voided_at,
            reason_code,
            f"Payment {payment.payment_reference} was voided ({reason_code})",
        )
        return {
            "payment_reference": payment.payment_reference,
            "claim_reference": payment.claim_reference,
            "determination_reference": payment.determination_reference,
            "determination_version": payment.determination_version,
            "paid_amount_usd": payment.paid_amount_usd,
            "payment_date": payment.payment_date,
            "standing": payment.standing,
            "void_reason_code": payment.void_reason_code,
            "voided_at": voided_at,
            "reference_reusable": False,
        }

    @tool
    def list_portal_events(
        self,
        claim_reference: Optional[str] = None,
        event_type: Optional[str] = None,
        local_date: Optional[DateStr] = None,
        page: int = 1,
        page_size: int = 20,
    ) -> dict:
        """Read the claimant's own append-only trail, newest event first.

        Events are never edited or removed, so withdrawn claims, superseded
        determinations and voided payments still appear. An unknown claim_reference
        filter simply returns no rows.

        Args:
            claim_reference: Restrict to one claim's events; omit for the whole account trail.
            event_type: Restrict to one recorded event type; omit for all types.
            local_date: America/New_York calendar date (YYYY-MM-DD) to filter on.
            page: 1-based page number; defaults to 1.
            page_size: Rows per page, 1 to 50; defaults to 20.

        Returns:
            items (each with event_id, claim_reference, event_type, subject_reference,
            occurred_at, local_date, reason_code, summary), plus page, page_size, total
            and has_more.
        """
        problem = self._page_args(page, page_size)
        if problem:
            return problem
        if claim_reference is not None and not isinstance(claim_reference, str):
            return _error("INVALID_ARGUMENT", "claim_reference must be a string when supplied.", "claim_reference")
        if event_type is not None:
            if not isinstance(event_type, str) or event_type not in EVENT_TYPES:
                return _error(
                    "INVALID_EVENT_TYPE",
                    "event_type must be one of " + ", ".join(EVENT_TYPES) + ".",
                    "event_type",
                )
        date_filter: Optional[str] = None
        if local_date is not None:
            parsed = _parse_calendar_date(local_date)
            if parsed is None:
                return _error("INVALID_LOCAL_DATE", "local_date must be a YYYY-MM-DD calendar date.", "local_date")
            date_filter = parsed.isoformat()

        employee = self.config.account.employee_number
        rows = [
            e
            for e in self.config.events.values()
            if e.employee_number == employee
            and (claim_reference is None or e.claim_reference == claim_reference)
            and (event_type is None or e.event_type == event_type)
            and (date_filter is None or e.local_date == date_filter)
        ]
        rows.sort(key=lambda e: (_instant_key(e.occurred_at), e.event_id), reverse=True)
        return self._slice([self._event_view(e) for e in rows], page, page_size)


TOOL_CLASS = EmployeePortal
