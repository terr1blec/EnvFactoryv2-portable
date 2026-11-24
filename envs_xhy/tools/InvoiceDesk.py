"""InvoiceDesk - Northlight Studio's deposit-invoicing desk (bookkeeper member).

Mirrors SignoffDesk signed acceptances and ProposalDesk revision standings, checks
that signing is complete for the current proposal revision, issues the 50% USD
deposit invoice due Net 15, records and reverses payments, and voids/re-issues when
a scope change supersedes the billed revision.
"""

import math
from datetime import date, datetime, timedelta
from decimal import Decimal, ROUND_HALF_UP
from typing import Annotated, Dict, List, Literal, Optional, Union
from zoneinfo import ZoneInfo

from pydantic import BaseModel, Field

from src.utils.decorator import tool

CENT = Decimal("0.01")
DEPOSIT_SHARE = Decimal("0.5")
NET_DAYS = 15

Instant = Annotated[str, Field(json_schema_extra={"format": "date-time"})]

INVOICE_STATUSES = ("DRAFT", "ISSUED", "PAID", "VOIDED", "DISCARDED")
PAYMENT_STATES = ("UNPAID", "PARTIALLY_PAID", "PAID")
VOID_REASON_CODES = (
    "SCOPE_CHANGE_SUPERSEDED_REVISION",
    "WRONG_REVISION_KEYED",
    "WRONG_AMOUNT_KEYED",
    "ACCEPTANCE_INVALIDATED",
    "DUPLICATE_INVOICE",
    "CLIENT_WITHDREW",
)
DISCARD_REASON_CODES = ("DRAFT_IN_ERROR", "SUPERSEDED_BEFORE_ISSUE")
PAYMENT_METHOD_CODES = ("BANK_TRANSFER", "CHEQUE", "CARD", "CASH")
REVERSAL_REASON_CODES = ("APPLIED_TO_WRONG_INVOICE", "FUNDS_RETURNED", "DUPLICATE_PAYMENT")
ACCEPTANCE_STATES = ("valid", "void", "expired", "superseded")
STANDING_STATES = ("awaiting_approval", "accepted", "superseded")
LIVE_STATUSES = ("DRAFT", "ISSUED", "PAID")


# --------------------------------------------------------------------------- #
# request validation helpers
# --------------------------------------------------------------------------- #
class _BadRequest(Exception):
    def __init__(self, code: str, message: str, field: Optional[str] = None):
        super().__init__(message)
        self.code = code
        self.message = message
        self.field = field


def _req_str(value, field: str) -> str:
    if value is None:
        raise _BadRequest("INVALID_ARGUMENT", f"{field} is required.", field)
    if not isinstance(value, str):
        raise _BadRequest("INVALID_ARGUMENT", f"{field} must be a string; got {type(value).__name__}.", field)
    if not value.strip():
        raise _BadRequest("INVALID_ARGUMENT", f"{field} must not be blank.", field)
    return value


def _opt_str(value, field: str) -> Optional[str]:
    if value is None:
        return None
    if not isinstance(value, str):
        raise _BadRequest("INVALID_ARGUMENT", f"{field} must be a string; got {type(value).__name__}.", field)
    return value


def _req_int(value, field: str, minimum: Optional[int] = None) -> int:
    if value is None:
        raise _BadRequest("INVALID_ARGUMENT", f"{field} is required.", field)
    if isinstance(value, bool) or not isinstance(value, int):
        raise _BadRequest("INVALID_ARGUMENT", f"{field} must be an integer; got {type(value).__name__}.", field)
    if minimum is not None and value < minimum:
        raise _BadRequest("INVALID_ARGUMENT", f"{field} must be at least {minimum}; got {value}.", field)
    return value


def _opt_int(value, field: str, minimum: Optional[int] = None) -> Optional[int]:
    if value is None:
        return None
    return _req_int(value, field, minimum)


def _req_money(value, field: str) -> Decimal:
    if value is None:
        raise _BadRequest("INVALID_ARGUMENT", f"{field} is required.", field)
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise _BadRequest("INVALID_ARGUMENT", f"{field} must be a number; got {type(value).__name__}.", field)
    if isinstance(value, float) and not math.isfinite(value):
        raise _BadRequest("INVALID_ARGUMENT", f"{field} must be a finite number.", field)
    amount = Decimal(str(value))
    if amount != amount.quantize(CENT):
        raise _BadRequest(
            "INVALID_AMOUNT",
            f"{field} must have at most 2 decimals; got {value}.",
            field,
        )
    return amount.quantize(CENT)


def _parse_instant(value: str) -> datetime:
    if not isinstance(value, str) or not value.strip():
        raise ValueError("must be a non-empty ISO 8601 instant string")
    text = value.strip()
    if text.endswith("Z") or text.endswith("z"):
        text = text[:-1] + "+00:00"
    parsed = datetime.fromisoformat(text)
    if parsed.tzinfo is None:
        raise ValueError("must include a UTC offset")
    return parsed


def _req_instant(value, field: str) -> datetime:
    if value is None:
        raise _BadRequest("INVALID_ARGUMENT", f"{field} is required.", field)
    if not isinstance(value, str):
        raise _BadRequest("INVALID_ARGUMENT", f"{field} must be a string instant; got {type(value).__name__}.", field)
    try:
        return _parse_instant(value)
    except ValueError as exc:
        raise _BadRequest(
            "INVALID_INSTANT",
            f"{field} must be an ISO 8601 instant with a UTC offset (e.g. 2026-07-20T11:12:00-04:00): {exc}.",
            field,
        )


def _opt_instant(value, field: str) -> Optional[datetime]:
    if value is None:
        return None
    return _req_instant(value, field)


def _req_date(value, field: str) -> date:
    text = _req_str(value, field)
    try:
        parsed = date.fromisoformat(text)
    except ValueError:
        raise _BadRequest(
            "INVALID_DATE",
            f"{field} must be a calendar date written as YYYY-MM-DD; got {text!r}.",
            field,
        )
    if parsed.isoformat() != text:
        raise _BadRequest(
            "INVALID_DATE",
            f"{field} must be a calendar date written as YYYY-MM-DD; got {text!r}.",
            field,
        )
    return parsed


def _opt_date(value, field: str) -> Optional[date]:
    if value is None:
        return None
    return _req_date(value, field)


def _choice(value, field: str, allowed, code: str = "INVALID_ARGUMENT") -> str:
    text = _req_str(value, field)
    if text not in allowed:
        raise _BadRequest(code, f"{field} must be one of {', '.join(allowed)}; got {text!r}.", field)
    return text


# --------------------------------------------------------------------------- #
# state models
# --------------------------------------------------------------------------- #
class InvoiceLine(BaseModel):
    line_number: int = Field(description="1-based position of the line on the invoice.")
    description: str = Field(description="Line text shown on the invoice.")
    quantity: float = Field(default=1.0, description="Quantity billed; always 1 for the deposit line.")
    unit_amount_usd: float = Field(description="Deposit amount in USD, 2 decimals.")
    line_amount_usd: float = Field(description="quantity x unit_amount_usd in USD, 2 decimals.")
    account_code: str = Field(default="200", description="Revenue account code from the reference catalogue.")
    tax_type: str = Field(default="NONE", description="Tax treatment; NONE means the total equals the deposit.")


class PaymentRecord(BaseModel):
    payment_reference: str = Field(description="Local payment identity, e.g. PAY-0001.")
    invoice_reference: str = Field(description="Invoice the payment was applied to.")
    amount_usd: float = Field(description="Amount received in USD, 2 decimals.")
    received_at: str = Field(description="Instant funds were received, studio local time with offset.")
    method_code: Literal["BANK_TRANSFER", "CHEQUE", "CARD", "CASH"] = Field(description="How the money arrived.")
    bank_reference: str = Field(description="Bank or cheque reference supplied by the bookkeeper.")
    status: Literal["applied", "reversed"] = Field(default="applied", description="Whether the money still counts.")
    reversed_at: Optional[str] = Field(default=None, description="Studio local instant of the reversal.")
    reversal_reason_code: Optional[str] = Field(default=None, description="Reference catalogue reversal reason.")


class AuditEvent(BaseModel):
    event_id: str = Field(description="Monotonic local identity, e.g. EVT-0001.")
    occurred_at: str = Field(description="UTC instant of the write.")
    actor: str = Field(description="Operator who performed the write.")
    event_type: str = Field(description="Event type, e.g. INVOICE_VOIDED.")
    subject_type: Literal["acceptance", "revision_standing", "invoice", "payment"] = Field(
        description="Record class the event concerns."
    )
    subject_reference: str = Field(description="Identity of the affected record.")
    before: Dict[str, Union[str, int, float, None]] = Field(default_factory=dict, description="Prior values.")
    after: Dict[str, Union[str, int, float, None]] = Field(default_factory=dict, description="New values.")


class AcceptanceBasis(BaseModel):
    acceptance_reference: str = Field(description="SignoffDesk acceptance identity, e.g. ACC-2001.")
    envelope_reference: str = Field(description="SignoffDesk signature envelope, e.g. ENV-3001.")
    proposal_reference: str = Field(description="ProposalDesk proposal the acceptance covers, e.g. PROP-1001.")
    revision_number: int = Field(description="Proposal revision the client accepted (not an asset revision).")
    asset_reference: Optional[str] = Field(default=None, description="DesignLibrary asset the revision cites.")
    asset_revision: Optional[int] = Field(default=None, description="DesignLibrary asset revision covered.")
    export_reference: Optional[str] = Field(default=None, description="Completed DesignLibrary export cited.")
    export_format: Optional[Literal["PDF", "PNG"]] = Field(default=None, description="Export format as delivered.")
    accepted_fee_total_usd: float = Field(description="Accepted fee total in USD, 2 decimals.")
    currency: str = Field(description="Currency of the accepted fee; billing requires USD.")
    signer_name: str = Field(description="Name of the client signatory who accepted the revision.")
    signer_role: str = Field(description="Role the signer held on the envelope.")
    signed_at: str = Field(description="Client signing instant, studio local time with offset.")
    studio_signer_name: Optional[str] = Field(default=None, description="Studio signatory who countersigned.")
    studio_signed_at: Optional[str] = Field(default=None, description="Countersigning instant, local time.")
    completed_at: Optional[str] = Field(default=None, description="Instant the envelope reached completed.")
    state: Literal["valid", "void", "expired", "superseded"] = Field(description="Peer-supplied envelope outcome.")
    state_reason: Optional[str] = Field(default=None, description="Peer-supplied explanation for a blocking state.")
    superseded_by_revision: Optional[int] = Field(default=None, description="Proposal revision that replaced this.")
    mirror_version: int = Field(default=1, description="Increments each time a differing payload is stored.")
    recorded_at: str = Field(description="UTC instant the current mirror version was recorded.")
    recorded_by: str = Field(description="Operator who recorded the mirror.")


class ProposalRevisionStanding(BaseModel):
    standing_key: str = Field(description="Identity of the standing row: '<proposal_reference>#rev<n>'.")
    proposal_reference: str = Field(description="ProposalDesk proposal reference.")
    revision_number: int = Field(description="Proposal revision number.")
    state: Literal["awaiting_approval", "accepted", "superseded"] = Field(description="Peer-supplied revision state.")
    fee_total_usd: float = Field(description="Revision fee total in USD, 2 decimals.")
    currency: str = Field(description="Currency of the revision fee; must be USD to bill.")
    issued_at: str = Field(description="Instant ProposalDesk issued the revision, local time with offset.")
    supersedes_revision: Optional[int] = Field(default=None, description="Earlier revision this one replaces.")
    superseded_by_revision: Optional[int] = Field(default=None, description="Later revision that replaced this one.")
    mirror_version: int = Field(default=1, description="Increments each time a differing payload is stored.")
    recorded_at: str = Field(description="UTC instant the current mirror version was recorded.")


class DepositInvoice(BaseModel):
    invoice_reference: str = Field(description="Local invoice identity, e.g. DINV-0001; immutable.")
    invoice_number: Optional[str] = Field(default=None, description="Studio-visible number, e.g. INV-0001; set on issue.")
    status: Literal["DRAFT", "ISSUED", "PAID", "VOIDED", "DISCARDED"] = Field(default="DRAFT", description="Lifecycle status.")
    proposal_reference: str = Field(description="Proposal billed, copied from the acceptance.")
    revision_number: int = Field(description="Proposal revision billed, copied from the acceptance.")
    acceptance_reference: str = Field(description="Acceptance that authorises the invoice.")
    envelope_reference: str = Field(description="Signature envelope behind the acceptance.")
    bill_to_name: str = Field(description="Client business billed.")
    currency: str = Field(default="USD", description="Always USD.")
    issue_date: str = Field(description="Invoice date, YYYY-MM-DD.")
    due_date: str = Field(description="issue_date + 15 calendar days under NET_15.")
    payment_terms_code: str = Field(default="NET_15", description="Only term this desk issues.")
    deposit_percentage: float = Field(default=50.0, description="Fixed 50% deposit share.")
    accepted_fee_total_usd: float = Field(description="Accepted fee copied from the acceptance.")
    subtotal_usd: float = Field(description="Sum of line amounts in USD.")
    total_usd: float = Field(description="Subtotal plus zero tax in USD.")
    amount_paid_usd: float = Field(default=0.0, description="Sum of applied payments in USD.")
    amount_due_usd: float = Field(description="total_usd - amount_paid_usd while live; 0 once retired.")
    payment_state: Literal["UNPAID", "PARTIALLY_PAID", "PAID"] = Field(default="UNPAID", description="Derived from amounts.")
    reference: Optional[str] = Field(default=None, description="Free-text invoice reference.")
    memo: Optional[str] = Field(default=None, description="Optional memo shown on the invoice.")
    replaces_invoice_reference: Optional[str] = Field(default=None, description="Voided invoice this one replaces.")
    replaced_by_invoice_reference: Optional[str] = Field(default=None, description="Replacement invoice reference.")
    void_reason_code: Optional[str] = Field(default=None, description="Void reason from the reference catalogue.")
    voided_at: Optional[str] = Field(default=None, description="Studio local instant of the void.")
    discard_reason_code: Optional[str] = Field(default=None, description="Discard reason from the catalogue.")
    paid_on_date: Optional[str] = Field(default=None, description="Studio local date the invoice became fully paid.")
    created_at: str = Field(description="UTC instant the draft was created.")
    created_by: str = Field(description="Operator who created the draft.")
    updated_at: str = Field(description="UTC instant of the most recent change.")
    lines: List[InvoiceLine] = Field(default_factory=list, description="Ordered invoice lines.")


class PaymentTerm(BaseModel):
    code: str = Field(description="Term code, e.g. NET_15.")
    net_days: int = Field(description="Calendar days from the issue date.")
    day_basis: str = Field(description="How the days are counted.")


class AccountCode(BaseModel):
    code: str = Field(description="Revenue account code.")
    name: str = Field(description="Account name.")


class ReferenceCatalog(BaseModel):
    invoice_statuses: List[str] = Field(default_factory=lambda: list(INVOICE_STATUSES), description="Invoice lifecycle statuses.")
    payment_states: List[str] = Field(default_factory=lambda: list(PAYMENT_STATES), description="Derived payment states.")
    void_reason_codes: List[str] = Field(default_factory=lambda: list(VOID_REASON_CODES), description="Accepted void reasons.")
    discard_reason_codes: List[str] = Field(default_factory=lambda: list(DISCARD_REASON_CODES), description="Accepted discard reasons.")
    payment_method_codes: List[str] = Field(default_factory=lambda: list(PAYMENT_METHOD_CODES), description="Accepted payment methods.")
    payment_reversal_reason_codes: List[str] = Field(default_factory=lambda: list(REVERSAL_REASON_CODES), description="Accepted reversal reasons.")
    payment_terms: List[PaymentTerm] = Field(
        default_factory=lambda: [PaymentTerm(code="NET_15", net_days=NET_DAYS, day_basis="calendar")],
        description="Only payment term this desk issues.",
    )
    deposit_percentage: float = Field(default=50.0, description="Fixed share of the accepted fee billed as the deposit.")
    currency: str = Field(default="USD", description="Only currency this desk issues.")
    account_codes: List[AccountCode] = Field(
        default_factory=lambda: [AccountCode(code="200", name="Sales")],
        description="Deposit income account.",
    )
    tax_types: List[str] = Field(default_factory=lambda: ["NONE"], description="Tax treatment of the deposit line.")
    timezone: str = Field(default="America/New_York", description="Studio local zone.")
    amount_decimals: int = Field(default=2, description="Stored precision for every USD amount.")
    rounding: str = Field(default="HALF_UP", description="Rounding applied to the deposit computation.")


class InvoiceDeskState(BaseModel):
    current_time: str = Field(default="2026-07-20T14:00:00+00:00", description="Environment clock (UTC instant).")
    bookkeeper: str = Field(default="bookkeeper", description="The signed-in bookkeeper who records every write.")
    reference: ReferenceCatalog = Field(default_factory=ReferenceCatalog, description="Read-only reference catalogue.")
    acceptances: Dict[str, AcceptanceBasis] = Field(default_factory=dict, description="Mirrored SignoffDesk acceptances.")
    revision_standings: Dict[str, ProposalRevisionStanding] = Field(default_factory=dict, description="Mirrored ProposalDesk revisions.")
    invoices: Dict[str, DepositInvoice] = Field(default_factory=dict, description="Deposit invoices by invoice_reference.")
    payments: Dict[str, PaymentRecord] = Field(default_factory=dict, description="Payments by payment_reference.")
    audit_events: Dict[str, AuditEvent] = Field(default_factory=dict, description="Append-only audit trail by event_id.")
    invoice_seq: int = Field(default=0, description="Last allocated DINV number.")
    invoice_number_seq: int = Field(default=0, description="Last allocated INV number.")
    payment_seq: int = Field(default=0, description="Last allocated PAY number.")
    event_seq: int = Field(default=0, description="Last allocated EVT number.")


AUTHORING_POLICY = {
    "seed": ["/acceptances", "/revision_standings"],
    "advance": ["/acceptances", "/revision_standings"],
    "protected": [
        "/invoices",
        "/payments",
        "/audit_events",
        "/reference",
        "/bookkeeper",
        "/invoice_seq",
        "/invoice_number_seq",
        "/payment_seq",
        "/event_seq",
    ],
    "collections": {
        "/acceptances": {"key": "acceptance_reference"},
        "/revision_standings": {"key": "standing_key"},
    },
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Domain invariants for Seed/Advance writes (path permissions are the host's job)."""
    acceptances = after.get("acceptances") or {}
    standings = after.get("revision_standings") or {}
    invoices = after.get("invoices") or {}
    payments = after.get("payments") or {}

    for key, acc in acceptances.items():
        if not isinstance(acc, dict):
            raise ValueError(f"acceptances/{key} must be an object with the acceptance fields")
        if acc.get("acceptance_reference") != key:
            raise ValueError(
                f"acceptances/{key}.acceptance_reference must equal the row key '{key}'; "
                f"got {acc.get('acceptance_reference')!r}"
            )
        if acc.get("state") not in ACCEPTANCE_STATES:
            raise ValueError(
                f"acceptances/{key}.state must be one of {', '.join(ACCEPTANCE_STATES)}; got {acc.get('state')!r}"
            )
        if acc.get("state") != "valid" and not str(acc.get("state_reason") or "").strip():
            raise ValueError(
                f"acceptances/{key}.state_reason must explain the {acc.get('state')!r} state; "
                f"supply a non-blank reason"
            )
        prior = (before.get("acceptances") or {}).get(key)
        if isinstance(prior, dict):
            for frozen in ("proposal_reference", "revision_number"):
                if prior.get(frozen) != acc.get(frozen):
                    raise ValueError(
                        f"acceptances/{key}.{frozen} is immutable ({prior.get(frozen)!r} -> {acc.get(frozen)!r}); "
                        f"record a different acceptance_reference instead"
                    )

    for key, st in standings.items():
        if not isinstance(st, dict):
            raise ValueError(f"revision_standings/{key} must be an object with the standing fields")
        if st.get("standing_key") != key:
            raise ValueError(
                f"revision_standings/{key}.standing_key must equal the row key '{key}'; got {st.get('standing_key')!r}"
            )
        if st.get("state") not in STANDING_STATES:
            raise ValueError(
                f"revision_standings/{key}.state must be one of {', '.join(STANDING_STATES)}; got {st.get('state')!r}"
            )
        if not isinstance(st.get("revision_number"), int) or st.get("revision_number", 0) < 1:
            raise ValueError(f"revision_standings/{key}.revision_number must be an integer >= 1")
        prior = (before.get("revision_standings") or {}).get(key)
        if isinstance(prior, dict):
            for frozen in ("proposal_reference", "revision_number"):
                if prior.get(frozen) != st.get(frozen):
                    raise ValueError(
                        f"revision_standings/{key}.{frozen} is immutable ({prior.get(frozen)!r} -> {st.get(frozen)!r})"
                    )

    for key, inv in invoices.items():
        if not isinstance(inv, dict):
            raise ValueError(f"invoices/{key} must be an object")
        if inv.get("invoice_reference") != key:
            raise ValueError(f"invoices/{key}.invoice_reference must equal the row key '{key}'")
        if inv.get("acceptance_reference") not in acceptances:
            raise ValueError(
                f"invoices/{key}.acceptance_reference {inv.get('acceptance_reference')!r} has no mirrored acceptance; "
                f"known acceptances: {', '.join(sorted(acceptances)) or 'none'}"
            )
        prior = (before.get("invoices") or {}).get(key)
        if isinstance(prior, dict) and prior.get("invoice_number") != inv.get("invoice_number"):
            if prior.get("invoice_number") is not None:
                raise ValueError(
                    f"invoices/{key}.invoice_number is immutable once issued "
                    f"({prior.get('invoice_number')!r} -> {inv.get('invoice_number')!r})"
                )

    for key, pay in payments.items():
        if not isinstance(pay, dict):
            raise ValueError(f"payments/{key} must be an object")
        if pay.get("payment_reference") != key:
            raise ValueError(f"payments/{key}.payment_reference must equal the row key '{key}'")
        if pay.get("invoice_reference") not in invoices:
            raise ValueError(
                f"payments/{key}.invoice_reference {pay.get('invoice_reference')!r} has no invoice; "
                f"known invoices: {', '.join(sorted(invoices)) or 'none'}"
            )

    for key, inv in invoices.items():
        applied = Decimal("0")
        for pay in payments.values():
            if pay.get("invoice_reference") == key and pay.get("status") == "applied":
                applied += Decimal(str(pay.get("amount_usd", 0)))
        applied = applied.quantize(CENT)
        recorded = Decimal(str(inv.get("amount_paid_usd", 0))).quantize(CENT)
        if applied != recorded:
            raise ValueError(
                f"invoices/{key}.amount_paid_usd is {recorded} but the applied payments total {applied}; "
                f"set amount_paid_usd to {applied}"
            )


# --------------------------------------------------------------------------- #
# environment
# --------------------------------------------------------------------------- #
class InvoiceDesk:
    """Northlight Studio's deposit-invoicing desk, operated by the bookkeeper."""

    def __init__(self, config: dict):
        self.config = InvoiceDeskState(**config)

    # ----------------------------- clock / helpers ------------------------- #
    def _now(self) -> datetime:
        return _parse_instant(self.config.current_time)

    def _zone(self) -> ZoneInfo:
        return ZoneInfo(self.config.reference.timezone)

    def _local_now(self) -> datetime:
        return self._now().astimezone(self._zone())

    def _today(self) -> str:
        return self._local_now().date().isoformat()

    def _local_instant(self, moment: datetime) -> str:
        return moment.astimezone(self._zone()).isoformat()

    def _local_date_of(self, moment: datetime) -> str:
        return moment.astimezone(self._zone()).date().isoformat()

    def _err(self, code: str, message: str, field: Optional[str] = None) -> dict:
        return {"error": {"code": code, "message": message, "field": field}}

    def _audit(
        self,
        event_type: str,
        subject_type: str,
        subject_reference: str,
        before: Optional[dict] = None,
        after: Optional[dict] = None,
    ) -> None:
        self.config.event_seq += 1
        event_id = f"EVT-{self.config.event_seq:04d}"
        while event_id in self.config.audit_events:
            self.config.event_seq += 1
            event_id = f"EVT-{self.config.event_seq:04d}"
        self.config.audit_events[event_id] = AuditEvent(
            event_id=event_id,
            occurred_at=self.config.current_time,
            actor=self.config.bookkeeper,
            event_type=event_type,
            subject_type=subject_type,
            subject_reference=subject_reference,
            before=before or {},
            after=after or {},
        )

    def _alloc(self, prefix: str, seq_field: str, taken) -> str:
        seq = getattr(self.config, seq_field)
        existing = set(taken)
        highest = seq
        for ref in existing:
            if not ref.startswith(prefix):
                continue
            tail = ref[len(prefix):]
            if tail.isdigit():
                highest = max(highest, int(tail))
        number = highest + 1
        while f"{prefix}{number:04d}" in existing:
            number += 1
        setattr(self.config, seq_field, number)
        return f"{prefix}{number:04d}"

    # ----------------------------- money / dates --------------------------- #
    def _money(self, value) -> Decimal:
        return Decimal(str(value)).quantize(CENT, rounding=ROUND_HALF_UP)

    def _deposit_for(self, accepted_fee_usd) -> Decimal:
        return (self._money(accepted_fee_usd) * DEPOSIT_SHARE).quantize(CENT, rounding=ROUND_HALF_UP)

    def _due_date_for(self, issue_date: str) -> str:
        return (date.fromisoformat(issue_date) + timedelta(days=NET_DAYS)).isoformat()

    # ----------------------------- lookups --------------------------------- #
    def _standing_key(self, proposal_reference: str, revision_number: int) -> str:
        return f"{proposal_reference}#rev{revision_number}"

    def _standing(self, proposal_reference: str, revision_number: int) -> Optional[ProposalRevisionStanding]:
        return self.config.revision_standings.get(self._standing_key(proposal_reference, revision_number))

    def _current_revision(self, proposal_reference: str) -> Optional[int]:
        numbers = [
            st.revision_number
            for st in self.config.revision_standings.values()
            if st.proposal_reference == proposal_reference
        ]
        return max(numbers) if numbers else None

    def _payments_for(self, invoice_reference: str) -> List[PaymentRecord]:
        rows = [p for p in self.config.payments.values() if p.invoice_reference == invoice_reference]
        return sorted(rows, key=lambda p: p.payment_reference)

    def _applied_total(self, invoice_reference: str) -> Decimal:
        total = Decimal("0")
        for pay in self._payments_for(invoice_reference):
            if pay.status == "applied":
                total += Decimal(str(pay.amount_usd))
        return total.quantize(CENT, rounding=ROUND_HALF_UP)

    def _live_invoice_for(self, proposal_reference: str, revision_number: int, exclude: Optional[str] = None):
        for inv in sorted(self.config.invoices.values(), key=lambda i: i.invoice_reference):
            if inv.proposal_reference != proposal_reference or inv.revision_number != revision_number:
                continue
            if inv.status not in LIVE_STATUSES:
                continue
            if exclude is not None and inv.invoice_reference == exclude:
                continue
            return inv
        return None

    def _invoice_for_acceptance(self, acceptance_reference: str, exclude: Optional[str] = None):
        for inv in sorted(self.config.invoices.values(), key=lambda i: i.invoice_reference):
            if inv.acceptance_reference != acceptance_reference:
                continue
            if inv.status in ("VOIDED", "DISCARDED"):
                continue
            if exclude is not None and inv.invoice_reference == exclude:
                continue
            return inv
        return None

    # ----------------------------- eligibility ----------------------------- #
    def _eligibility(self, acc: AcceptanceBasis, exclude: Optional[str] = None) -> dict:
        current = self._current_revision(acc.proposal_reference)
        live = self._live_invoice_for(acc.proposal_reference, acc.revision_number, exclude)
        already = self._invoice_for_acceptance(acc.acceptance_reference, exclude)

        def blocked(code: str, message: str) -> dict:
            return {
                "eligible": False,
                "blocking_code": code,
                "message": message,
                "current_revision_number": current,
                "live_invoice_reference": live.invoice_reference if live else None,
            }

        if acc.state != "valid":
            return blocked(
                "ACCEPTANCE_NOT_VALID",
                f"Acceptance {acc.acceptance_reference} state is {acc.state}"
                + (f" ({acc.state_reason})" if acc.state_reason else "")
                + "; only a valid acceptance can be billed.",
            )
        if current is None:
            return blocked(
                "REVISION_STANDING_MISSING",
                f"No proposal revision standing is recorded for {acc.proposal_reference}; "
                f"record the ProposalDesk revision facts before billing.",
            )
        if acc.revision_number != current:
            return blocked(
                "STALE_REVISION",
                f"Acceptance {acc.acceptance_reference} covers revision {acc.revision_number} but revision "
                f"{current} is the current revision of {acc.proposal_reference}.",
            )
        if acc.currency != "USD":
            return blocked(
                "FEE_NOT_BILLABLE",
                f"Acceptance {acc.acceptance_reference} currency is {acc.currency}; this desk bills in USD only.",
            )
        fee = self._money(acc.accepted_fee_total_usd)
        if fee <= Decimal("0"):
            return blocked(
                "FEE_NOT_BILLABLE",
                f"Acceptance {acc.acceptance_reference} accepted fee {fee} must be greater than zero to bill a deposit.",
            )
        standing = self._standing(acc.proposal_reference, acc.revision_number)
        if standing is None:
            return blocked(
                "REVISION_STANDING_MISSING",
                f"No standing recorded for {acc.proposal_reference} revision {acc.revision_number}.",
            )
        if standing.currency != "USD":
            return blocked(
                "FEE_DISAGREES_WITH_REVISION",
                f"Revision {acc.revision_number} of {acc.proposal_reference} is priced in {standing.currency}; "
                f"billing requires USD.",
            )
        if fee != self._money(standing.fee_total_usd):
            return blocked(
                "FEE_DISAGREES_WITH_REVISION",
                f"Accepted fee {fee} does not equal the recorded revision {acc.revision_number} fee "
                f"{self._money(standing.fee_total_usd)} for {acc.proposal_reference}.",
            )
        if live is not None:
            return blocked(
                "LIVE_INVOICE_EXISTS",
                f"{live.invoice_reference} is already {live.status} for {acc.proposal_reference} "
                f"revision {acc.revision_number}.",
            )
        if already is not None:
            return blocked(
                "ACCEPTANCE_ALREADY_INVOICED",
                f"Acceptance {acc.acceptance_reference} is already invoiced by {already.invoice_reference} "
                f"({already.status}).",
            )
        return {
            "eligible": True,
            "blocking_code": None,
            "message": None,
            "current_revision_number": current,
            "live_invoice_reference": None,
        }

    # ----------------------------- serializers ----------------------------- #
    def _payment_payload(self, pay: PaymentRecord) -> dict:
        return {
            "payment_reference": pay.payment_reference,
            "invoice_reference": pay.invoice_reference,
            "amount_usd": pay.amount_usd,
            "received_at": pay.received_at,
            "method_code": pay.method_code,
            "bank_reference": pay.bank_reference,
            "status": pay.status,
            "reversed_at": pay.reversed_at,
            "reversal_reason_code": pay.reversal_reason_code,
        }

    def _line_payload(self, line: InvoiceLine) -> dict:
        return {
            "line_number": line.line_number,
            "description": line.description,
            "quantity": line.quantity,
            "unit_amount_usd": line.unit_amount_usd,
            "line_amount_usd": line.line_amount_usd,
            "account_code": line.account_code,
            "tax_type": line.tax_type,
        }

    def _invoice_payload(self, inv: DepositInvoice) -> dict:
        return {
            "invoice_reference": inv.invoice_reference,
            "invoice_number": inv.invoice_number,
            "status": inv.status,
            "proposal_reference": inv.proposal_reference,
            "revision_number": inv.revision_number,
            "acceptance_reference": inv.acceptance_reference,
            "envelope_reference": inv.envelope_reference,
            "bill_to_name": inv.bill_to_name,
            "currency": inv.currency,
            "issue_date": inv.issue_date,
            "due_date": inv.due_date,
            "payment_terms_code": inv.payment_terms_code,
            "deposit_percentage": inv.deposit_percentage,
            "accepted_fee_total_usd": inv.accepted_fee_total_usd,
            "subtotal_usd": inv.subtotal_usd,
            "total_usd": inv.total_usd,
            "amount_paid_usd": inv.amount_paid_usd,
            "amount_due_usd": inv.amount_due_usd,
            "payment_state": inv.payment_state,
            "reference": inv.reference,
            "memo": inv.memo,
            "replaces_invoice_reference": inv.replaces_invoice_reference,
            "replaced_by_invoice_reference": inv.replaced_by_invoice_reference,
            "void_reason_code": inv.void_reason_code,
            "voided_at": inv.voided_at,
            "discard_reason_code": inv.discard_reason_code,
            "paid_on_date": inv.paid_on_date,
            "created_at": inv.created_at,
            "created_by": inv.created_by,
            "updated_at": inv.updated_at,
            "lines": [self._line_payload(line) for line in sorted(inv.lines, key=lambda x: x.line_number)],
            "payments": [self._payment_payload(p) for p in self._payments_for(inv.invoice_reference)],
        }

    def _acceptance_payload(self, acc: AcceptanceBasis) -> dict:
        return {
            "acceptance_reference": acc.acceptance_reference,
            "envelope_reference": acc.envelope_reference,
            "proposal_reference": acc.proposal_reference,
            "revision_number": acc.revision_number,
            "asset_reference": acc.asset_reference,
            "asset_revision": acc.asset_revision,
            "export_reference": acc.export_reference,
            "export_format": acc.export_format,
            "accepted_fee_total_usd": acc.accepted_fee_total_usd,
            "currency": acc.currency,
            "signer_name": acc.signer_name,
            "signer_role": acc.signer_role,
            "signed_at": acc.signed_at,
            "studio_signer_name": acc.studio_signer_name,
            "studio_signed_at": acc.studio_signed_at,
            "completed_at": acc.completed_at,
            "state": acc.state,
            "state_reason": acc.state_reason,
            "superseded_by_revision": acc.superseded_by_revision,
            "mirror_version": acc.mirror_version,
            "recorded_at": acc.recorded_at,
            "recorded_by": acc.recorded_by,
        }

    def _standing_payload(self, st: ProposalRevisionStanding, current: Optional[int] = None) -> dict:
        return {
            "proposal_reference": st.proposal_reference,
            "revision_number": st.revision_number,
            "state": st.state,
            "fee_total_usd": st.fee_total_usd,
            "currency": st.currency,
            "issued_at": st.issued_at,
            "supersedes_revision": st.supersedes_revision,
            "superseded_by_revision": st.superseded_by_revision,
            "mirror_version": st.mirror_version,
            "recorded_at": st.recorded_at,
            "current": current is not None and st.revision_number == current,
        }

    def _verdict(self, inv: DepositInvoice) -> dict:
        current = self._current_revision(inv.proposal_reference)
        revision_current = current is not None and inv.revision_number == current
        acc = self.config.acceptances.get(inv.acceptance_reference)
        blocking = None
        if not revision_current:
            blocking = "SUPERSEDED_REVISION"
        elif acc is not None and acc.state != "valid":
            blocking = "ACCEPTANCE_NOT_VALID"
        return {
            "revision_current": revision_current,
            "current_revision_number": current,
            "supersession_state": "current" if revision_current else "superseded",
            "is_overdue": inv.payment_state != "PAID" and self._today() > inv.due_date,
            "blocking_code": blocking,
        }

    # === TOOLS ===

    @tool
    def get_reference_data(self) -> dict:
        """Return the desk's read-only reference catalogue of closed sets and fixed terms.

        Returns:
            dict: The catalogue object with invoice_statuses, payment_states, void_reason_codes,
            discard_reason_codes, payment_method_codes, payment_reversal_reason_codes, payment_terms,
            deposit_percentage, currency, account_codes, tax_types, timezone, amount_decimals and rounding.
        """
        ref = self.config.reference
        return {
            "invoice_statuses": list(ref.invoice_statuses),
            "payment_states": list(ref.payment_states),
            "void_reason_codes": list(ref.void_reason_codes),
            "discard_reason_codes": list(ref.discard_reason_codes),
            "payment_method_codes": list(ref.payment_method_codes),
            "payment_reversal_reason_codes": list(ref.payment_reversal_reason_codes),
            "payment_terms": [
                {"code": t.code, "net_days": t.net_days, "day_basis": t.day_basis} for t in ref.payment_terms
            ],
            "deposit_percentage": ref.deposit_percentage,
            "currency": ref.currency,
            "account_codes": [{"code": a.code, "name": a.name} for a in ref.account_codes],
            "tax_types": list(ref.tax_types),
            "timezone": ref.timezone,
            "amount_decimals": ref.amount_decimals,
            "rounding": ref.rounding,
        }

    @tool
    def record_acceptance(
        self,
        acceptance_reference: str,
        envelope_reference: str,
        proposal_reference: str,
        revision_number: int,
        accepted_fee_total_usd: float,
        currency: str,
        signer_name: str,
        signer_role: str,
        signed_at: Instant,
        state: Literal["valid", "void", "expired", "superseded"],
        asset_reference: Optional[str] = None,
        asset_revision: Optional[int] = None,
        export_reference: Optional[str] = None,
        export_format: Optional[Literal["PDF", "PNG"]] = None,
        studio_signer_name: Optional[str] = None,
        studio_signed_at: Optional[Instant] = None,
        completed_at: Optional[Instant] = None,
        state_reason: Optional[str] = None,
        superseded_by_revision: Optional[int] = None,
    ) -> dict:
        """Mirror a SignoffDesk signed acceptance so the revision it covers can be billed.

        Recording is idempotent by acceptance_reference: an identical payload changes nothing and
        returns recorded false, while a differing payload (a peer correction) increments
        mirror_version and keeps the prior values in the audit trail. No invoice is created or
        withdrawn here.

        Args:
            acceptance_reference: SignoffDesk acceptance identity, e.g. ACC-2001.
            envelope_reference: Signature envelope the acceptance came from, e.g. ENV-3001.
            proposal_reference: Proposal the acceptance covers, e.g. PROP-1001.
            revision_number: Proposal revision accepted (1, 2, ...); not an asset revision.
            accepted_fee_total_usd: Accepted fee total in USD with at most 2 decimals.
            currency: Currency of the accepted fee; must be USD to bill.
            signer_name: Name of the client signatory.
            signer_role: Role the signer held on the envelope, e.g. client signatory.
            signed_at: Client signing instant in studio local time with offset.
            state: Peer-supplied envelope outcome: valid, void, expired or superseded.
            asset_reference: DesignLibrary asset the revision cites, e.g. AST-1001.
            asset_revision: DesignLibrary asset revision number covered.
            export_reference: Completed DesignLibrary export cited, e.g. EXP-4001.
            export_format: Export format as delivered: PDF or PNG.
            studio_signer_name: Name of the studio signatory who countersigned.
            studio_signed_at: Countersigning instant in studio local time with offset.
            completed_at: Instant the envelope reached completed status, local time with offset.
            state_reason: Peer-supplied explanation required when state is not valid.
            superseded_by_revision: Proposal revision that replaced this acceptance.

        Returns:
            dict: recorded flag, the stored acceptance mirror, and billing_eligibility with eligible,
            blocking_code, message, current_revision_number and live_invoice_reference.
        """
        try:
            acc_ref = _req_str(acceptance_reference, "acceptance_reference")
            env_ref = _req_str(envelope_reference, "envelope_reference")
            prop_ref = _req_str(proposal_reference, "proposal_reference")
            rev = _req_int(revision_number, "revision_number", 1)
            fee = _req_money(accepted_fee_total_usd, "accepted_fee_total_usd")
            if fee <= Decimal("0"):
                raise _BadRequest("INVALID_AMOUNT", "accepted_fee_total_usd must be greater than zero.", "accepted_fee_total_usd")
            cur = _req_str(currency, "currency")
            if cur != "USD":
                raise _BadRequest("FEE_NOT_BILLABLE", "currency must be USD; this desk bills in USD only.", "currency")
            signer = _req_str(signer_name, "signer_name")
            role = _req_str(signer_role, "signer_role")
            signed_moment = _req_instant(signed_at, "signed_at")
            peer_state = _choice(state, "state", ACCEPTANCE_STATES, "INVALID_ACCEPTANCE_STATE")
            asset_ref = _opt_str(asset_reference, "asset_reference")
            asset_rev = _opt_int(asset_revision, "asset_revision", 1)
            export_ref = _opt_str(export_reference, "export_reference")
            if export_format is not None and export_format not in ("PDF", "PNG"):
                raise _BadRequest("INVALID_EXPORT_FORMAT", "export_format must be PDF or PNG.", "export_format")
            studio_signer = _opt_str(studio_signer_name, "studio_signer_name")
            studio_moment = _opt_instant(studio_signed_at, "studio_signed_at")
            completed_moment = _opt_instant(completed_at, "completed_at")
            reason = _opt_str(state_reason, "state_reason")
            superseded_by = _opt_int(superseded_by_revision, "superseded_by_revision", 1)

            if peer_state != "valid" and not (reason and reason.strip()):
                raise _BadRequest(
                    "STATE_REASON_REQUIRED",
                    f"state_reason is required when state is {peer_state}.",
                    "state_reason",
                )
            if signed_moment > self._now():
                raise _BadRequest(
                    "SIGNED_AT_IN_FUTURE",
                    f"signed_at {signed_at} is later than the current time {self.config.current_time}.",
                    "signed_at",
                )
            if studio_moment is not None and studio_moment > self._now():
                raise _BadRequest("SIGNED_AT_IN_FUTURE", "studio_signed_at is later than the current time.", "studio_signed_at")
            if completed_moment is not None and completed_moment > self._now():
                raise _BadRequest("SIGNED_AT_IN_FUTURE", "completed_at is later than the current time.", "completed_at")
            standing = self._standing(prop_ref, rev)
            if standing is not None and signed_moment < _parse_instant(standing.issued_at):
                raise _BadRequest(
                    "SIGNED_BEFORE_REVISION_ISSUED",
                    f"signed_at {signed_at} precedes the recorded issued_at {standing.issued_at} of "
                    f"{prop_ref} revision {rev}.",
                    "signed_at",
                )

            candidate = AcceptanceBasis(
                acceptance_reference=acc_ref,
                envelope_reference=env_ref,
                proposal_reference=prop_ref,
                revision_number=rev,
                asset_reference=asset_ref,
                asset_revision=asset_rev,
                export_reference=export_ref,
                export_format=export_format,
                accepted_fee_total_usd=float(fee),
                currency=cur,
                signer_name=signer,
                signer_role=role,
                signed_at=signed_at,
                studio_signer_name=studio_signer,
                studio_signed_at=studio_signed_at,
                completed_at=completed_at,
                state=peer_state,
                state_reason=reason,
                superseded_by_revision=superseded_by,
                mirror_version=1,
                recorded_at=self.config.current_time,
                recorded_by=self.config.bookkeeper,
            )
        except _BadRequest as exc:
            return self._err(exc.code, exc.message, exc.field)
        except Exception as exc:  # pragma: no cover - defensive
            return self._err("INVALID_ARGUMENT", str(exc), None)

        prior = self.config.acceptances.get(acc_ref)
        watched = (
            "envelope_reference",
            "proposal_reference",
            "revision_number",
            "asset_reference",
            "asset_revision",
            "export_reference",
            "export_format",
            "accepted_fee_total_usd",
            "currency",
            "signer_name",
            "signer_role",
            "signed_at",
            "studio_signer_name",
            "studio_signed_at",
            "completed_at",
            "state",
            "state_reason",
            "superseded_by_revision",
        )
        if prior is not None:
            before = {}
            after = {}
            for field in watched:
                old = getattr(prior, field)
                new = getattr(candidate, field)
                if old != new:
                    before[field] = old
                    after[field] = new
            if not before:
                return {
                    "recorded": False,
                    "acceptance": self._acceptance_payload(prior),
                    "billing_eligibility": self._eligibility(prior),
                }
            candidate.mirror_version = prior.mirror_version + 1
            self.config.acceptances[acc_ref] = candidate
            self._audit("ACCEPTANCE_MIRROR_CORRECTED", "acceptance", acc_ref, before, after)
            return {
                "recorded": True,
                "acceptance": self._acceptance_payload(candidate),
                "billing_eligibility": self._eligibility(candidate),
            }

        self.config.acceptances[acc_ref] = candidate
        self._audit(
            "ACCEPTANCE_MIRRORED",
            "acceptance",
            acc_ref,
            {},
            {
                "proposal_reference": prop_ref,
                "revision_number": rev,
                "accepted_fee_total_usd": float(fee),
                "state": peer_state,
            },
        )
        return {
            "recorded": True,
            "acceptance": self._acceptance_payload(candidate),
            "billing_eligibility": self._eligibility(candidate),
        }

    @tool
    def record_revision_standing(
        self,
        proposal_reference: str,
        revision_number: int,
        state: Literal["awaiting_approval", "accepted", "superseded"],
        fee_total_usd: float,
        currency: str,
        issued_at: Instant,
        supersedes_revision: Optional[int] = None,
        superseded_by_revision: Optional[int] = None,
    ) -> dict:
        """Mirror a ProposalDesk proposal revision standing used for the revision-currency check.

        The highest recorded revision number for a proposal becomes the current revision, which
        makes earlier acceptances non-billable and flags live invoices on earlier revisions for
        retirement. No acceptance or invoice record is rewritten by this call.

        Args:
            proposal_reference: ProposalDesk proposal reference, e.g. PROP-1001.
            revision_number: Proposal revision number being recorded.
            state: Peer-supplied revision state: awaiting_approval, accepted or superseded.
            fee_total_usd: Revision fee total in USD with at most 2 decimals.
            currency: Currency of the revision fee; must be USD to bill.
            issued_at: Instant ProposalDesk issued the revision, studio local time with offset.
            supersedes_revision: Earlier revision this one replaces, lower than revision_number.
            superseded_by_revision: Later revision that replaced this one, when the peer reports it.

        Returns:
            dict: recorded flag, the stored revision_standing, the proposal's current_revision_number
            and invoices_flagged_for_retirement rows with invoice_reference, revision_number, status
            and required_action.
        """
        try:
            prop_ref = _req_str(proposal_reference, "proposal_reference")
            rev = _req_int(revision_number, "revision_number", 1)
            peer_state = _choice(state, "state", STANDING_STATES, "INVALID_REVISION_STATE")
            fee = _req_money(fee_total_usd, "fee_total_usd")
            if fee < Decimal("0"):
                raise _BadRequest("INVALID_AMOUNT", "fee_total_usd must not be negative.", "fee_total_usd")
            cur = _req_str(currency, "currency")
            issued_moment = _req_instant(issued_at, "issued_at")
            if issued_moment > self._now():
                raise _BadRequest(
                    "ISSUED_AT_IN_FUTURE",
                    f"issued_at {issued_at} is later than the current time {self.config.current_time}.",
                    "issued_at",
                )
            supersedes = _opt_int(supersedes_revision, "supersedes_revision", 1)
            if supersedes is not None and supersedes >= rev:
                raise _BadRequest(
                    "INVALID_SUPERSESSION",
                    f"supersedes_revision {supersedes} must be lower than revision_number {rev}.",
                    "supersedes_revision",
                )
            superseded_by = _opt_int(superseded_by_revision, "superseded_by_revision", 1)
            if superseded_by is not None and superseded_by <= rev:
                raise _BadRequest(
                    "INVALID_SUPERSESSION",
                    f"superseded_by_revision {superseded_by} must be higher than revision_number {rev}.",
                    "superseded_by_revision",
                )

            key = self._standing_key(prop_ref, rev)
            candidate = ProposalRevisionStanding(
                standing_key=key,
                proposal_reference=prop_ref,
                revision_number=rev,
                state=peer_state,
                fee_total_usd=float(fee),
                currency=cur,
                issued_at=issued_at,
                supersedes_revision=supersedes,
                superseded_by_revision=superseded_by,
                mirror_version=1,
                recorded_at=self.config.current_time,
            )
        except _BadRequest as exc:
            return self._err(exc.code, exc.message, exc.field)
        except Exception as exc:  # pragma: no cover - defensive
            return self._err("INVALID_ARGUMENT", str(exc), None)

        prior = self.config.revision_standings.get(key)
        recorded = True
        if prior is not None:
            before = {}
            after = {}
            for field in ("state", "fee_total_usd", "currency", "issued_at", "supersedes_revision", "superseded_by_revision"):
                old = getattr(prior, field)
                new = getattr(candidate, field)
                if old != new:
                    before[field] = old
                    after[field] = new
            if not before:
                recorded = False
                candidate = prior
            else:
                candidate.mirror_version = prior.mirror_version + 1
                self.config.revision_standings[key] = candidate
                self._audit(
                    "REVISION_STANDING_MIRROR_CORRECTED",
                    "revision_standing",
                    key,
                    before,
                    after,
                )
        if recorded and prior is None:
            self.config.revision_standings[key] = candidate
            self._audit(
                "REVISION_STANDING_MIRRORED",
                "revision_standing",
                key,
                {},
                {"state": peer_state, "fee_total_usd": float(fee), "issued_at": issued_at},
            )

        current = self._current_revision(prop_ref)
        flagged = []
        for inv in sorted(self.config.invoices.values(), key=lambda i: i.invoice_reference):
            if inv.proposal_reference != prop_ref:
                continue
            if current is not None and inv.revision_number < current and inv.status in LIVE_STATUSES:
                flagged.append(
                    {
                        "invoice_reference": inv.invoice_reference,
                        "revision_number": inv.revision_number,
                        "status": inv.status,
                        "required_action": "DISCARD" if inv.status == "DRAFT" else "VOID",
                    }
                )
        return {
            "recorded": recorded,
            "revision_standing": self._standing_payload(candidate, current),
            "current_revision_number": current,
            "invoices_flagged_for_retirement": flagged,
        }

    @tool
    def list_acceptances(
        self,
        proposal_reference: Optional[str] = None,
        revision_number: Optional[int] = None,
        state: Optional[Literal["valid", "void", "expired", "superseded"]] = None,
        completed_from: Optional[Instant] = None,
        completed_to: Optional[Instant] = None,
        limit: int = 25,
        offset: int = 0,
    ) -> dict:
        """List mirrored acceptances with each one's billing eligibility and existing invoice.

        Rows are newest-recorded first. Eligibility is derived now from the stored revision
        standings and invoices, so a stale revision or a blocking peer state is visible before any
        invoice is opened.

        Args:
            proposal_reference: Restrict to one proposal, e.g. PROP-1001.
            revision_number: Restrict to one proposal revision number.
            state: Restrict to one peer envelope state: valid, void, expired or superseded.
            completed_from: Inclusive lower bound on completed_at, ISO 8601 instant with offset.
            completed_to: Inclusive upper bound on completed_at, ISO 8601 instant with offset.
            limit: Page size, 1-100; default 25.
            offset: Rows to skip before returning results; default 0.

        Returns:
            dict: acceptances rows (mirror fields, billing_eligibility and invoice_reference), plus
            total, limit and offset for paging; an unmatched filter returns an empty array.
        """
        try:
            page_limit = _req_int(limit, "limit", 1)
            if page_limit > 100:
                raise _BadRequest("INVALID_PAGE_WINDOW", "limit must be between 1 and 100.", "limit")
            page_offset = _req_int(offset, "offset", 0)
            prop = _opt_str(proposal_reference, "proposal_reference")
            rev = _opt_int(revision_number, "revision_number", 1)
            peer_state = None
            if state is not None:
                peer_state = _choice(state, "state", ACCEPTANCE_STATES, "INVALID_ACCEPTANCE_STATE")
            lower = _opt_instant(completed_from, "completed_from")
            upper = _opt_instant(completed_to, "completed_to")
            if lower is not None and upper is not None and upper < lower:
                raise _BadRequest("INVALID_PAGE_WINDOW", "completed_to must not precede completed_from.", "completed_to")
        except _BadRequest as exc:
            return self._err(exc.code, exc.message, exc.field)

        rows = []
        for acc in sorted(
            self.config.acceptances.values(),
            key=lambda a: (a.recorded_at, a.acceptance_reference),
            reverse=True,
        ):
            if prop is not None and acc.proposal_reference != prop:
                continue
            if rev is not None and acc.revision_number != rev:
                continue
            if peer_state is not None and acc.state != peer_state:
                continue
            if lower is not None or upper is not None:
                if acc.completed_at is None:
                    continue
                moment = _parse_instant(acc.completed_at)
                if lower is not None and moment < lower:
                    continue
                if upper is not None and moment > upper:
                    continue
            row = self._acceptance_payload(acc)
            row["billing_eligibility"] = self._eligibility(acc)
            existing = self._invoice_for_acceptance(acc.acceptance_reference)
            if existing is None:
                issued = sorted(
                    (i for i in self.config.invoices.values() if i.acceptance_reference == acc.acceptance_reference),
                    key=lambda i: (i.created_at, i.invoice_reference),
                    reverse=True,
                )
                existing = issued[0] if issued else None
            row["invoice_reference"] = existing.invoice_reference if existing else None
            rows.append(row)

        return {
            "acceptances": rows[page_offset: page_offset + page_limit],
            "total": len(rows),
            "limit": page_limit,
            "offset": page_offset,
        }

    @tool
    def get_acceptance(self, acceptance_reference: str) -> dict:
        """Report one mirrored acceptance, its signing-status verdict and the current revision.

        Use this for the direct signing check: it says whether the mirrored envelope is completed
        and billable, why it is blocked when it is not, which proposal revision is current now, and
        whether the accepted fee still agrees with that revision. Nothing is written.

        Args:
            acceptance_reference: Acceptance to inspect, e.g. ACC-2001, from list_acceptances.

        Returns:
            dict: acceptance mirror, signing_status (status, billable, blocking_code, message),
            current_revision_number, revision_agreement (agrees, standing_fee_total_usd, message) and
            the invoices already raised against this acceptance with their statuses.
        """
        try:
            acc_ref = _req_str(acceptance_reference, "acceptance_reference")
        except _BadRequest as exc:
            return self._err(exc.code, exc.message, exc.field)
        acc = self.config.acceptances.get(acc_ref)
        if acc is None:
            return self._err("ACCEPTANCE_NOT_FOUND", f"No acceptance mirrored for {acc_ref}.", "acceptance_reference")

        eligibility = self._eligibility(acc)
        status_map = {
            "valid": "COMPLETED",
            "void": "VOIDED",
            "expired": "EXPIRED",
            "superseded": "SUPERSEDED",
        }
        standing = self._standing(acc.proposal_reference, acc.revision_number)
        if standing is None:
            agreement = {
                "agrees": False,
                "standing_fee_total_usd": None,
                "message": f"No revision standing recorded for {acc.proposal_reference} revision {acc.revision_number}.",
            }
        else:
            agrees = standing.currency == "USD" and self._money(standing.fee_total_usd) == self._money(
                acc.accepted_fee_total_usd
            )
            agreement = {
                "agrees": agrees,
                "standing_fee_total_usd": standing.fee_total_usd,
                "message": None
                if agrees
                else f"Accepted fee {self._money(acc.accepted_fee_total_usd)} does not match the recorded "
                f"revision {standing.revision_number} fee {self._money(standing.fee_total_usd)} in {standing.currency}.",
            }
        invoices = [
            {
                "invoice_reference": inv.invoice_reference,
                "invoice_number": inv.invoice_number,
                "status": inv.status,
                "total_usd": inv.total_usd,
                "payment_state": inv.payment_state,
            }
            for inv in sorted(self.config.invoices.values(), key=lambda i: i.invoice_reference)
            if inv.acceptance_reference == acc.acceptance_reference
        ]
        return {
            "acceptance": self._acceptance_payload(acc),
            "signing_status": {
                "status": status_map[acc.state],
                "billable": eligibility["eligible"],
                "blocking_code": eligibility["blocking_code"],
                "message": eligibility["message"],
            },
            "current_revision_number": eligibility["current_revision_number"],
            "revision_agreement": agreement,
            "invoices": invoices,
        }

    @tool
    def list_revision_standings(self, proposal_reference: str) -> dict:
        """List the mirrored ProposalDesk revisions of one proposal, flagging the current revision.

        Args:
            proposal_reference: Proposal whose revision standings to list, e.g. PROP-1001.

        Returns:
            dict: revisions ordered by revision_number ascending with a current flag, plus
            state_summary carrying current_revision_number and the live invoice references stranded
            on non-current revisions.
        """
        try:
            prop = _req_str(proposal_reference, "proposal_reference")
        except _BadRequest as exc:
            return self._err(exc.code, exc.message, exc.field)
        rows = sorted(
            (st for st in self.config.revision_standings.values() if st.proposal_reference == prop),
            key=lambda st: st.revision_number,
        )
        current = self._current_revision(prop)
        stranded = sorted(
            inv.invoice_reference
            for inv in self.config.invoices.values()
            if inv.proposal_reference == prop
            and inv.status in LIVE_STATUSES
            and current is not None
            and inv.revision_number != current
        )
        return {
            "revisions": [self._standing_payload(st, current) for st in rows],
            "state_summary": {
                "current_revision_number": current,
                "live_invoice_references_on_non_current_revisions": stranded,
            },
        }

    @tool
    def preview_deposit(self, acceptance_reference: str, issue_date: Optional[str] = None) -> dict:
        """Show the 50% deposit, issue date and Net 15 due date for an acceptance without writing.

        Applies the same billing gates as create_deposit_invoice and returns a coded verdict when
        the acceptance cannot be billed, so the money is reviewed before anything is created.

        Args:
            acceptance_reference: Acceptance to price, e.g. ACC-2001.
            issue_date: Optional proposed invoice date (YYYY-MM-DD), not later than the current
                studio local date; defaults to that date.

        Returns:
            dict: eligible true with accepted_fee_total_usd, deposit_amount_usd, currency, issue_date,
            due_date and existing_invoice_reference, or eligible false with blocking_code, message and
            current_revision_number.
        """
        try:
            acc_ref = _req_str(acceptance_reference, "acceptance_reference")
            proposed = _opt_date(issue_date, "issue_date")
            today = self._today()
            if proposed is not None and proposed.isoformat() > today:
                raise _BadRequest(
                    "ISSUE_DATE_IN_FUTURE",
                    f"issue_date {proposed.isoformat()} is later than the current studio local date {today}.",
                    "issue_date",
                )
        except _BadRequest as exc:
            return self._err(exc.code, exc.message, exc.field)
        acc = self.config.acceptances.get(acc_ref)
        if acc is None:
            return self._err("ACCEPTANCE_NOT_FOUND", f"No acceptance mirrored for {acc_ref}.", "acceptance_reference")

        eligibility = self._eligibility(acc)
        existing = self._invoice_for_acceptance(acc.acceptance_reference)
        if existing is None:
            existing = self._live_invoice_for(acc.proposal_reference, acc.revision_number)
        if not eligibility["eligible"]:
            return {
                "eligible": False,
                "blocking_code": eligibility["blocking_code"],
                "message": eligibility["message"],
                "acceptance_reference": acc.acceptance_reference,
                "proposal_reference": acc.proposal_reference,
                "revision_number": acc.revision_number,
                "current_revision_number": eligibility["current_revision_number"],
                "existing_invoice_reference": existing.invoice_reference if existing else None,
            }

        effective_issue = proposed.isoformat() if proposed is not None else today
        return {
            "eligible": True,
            "acceptance_reference": acc.acceptance_reference,
            "proposal_reference": acc.proposal_reference,
            "revision_number": acc.revision_number,
            "accepted_fee_total_usd": float(self._money(acc.accepted_fee_total_usd)),
            "deposit_percentage": self.config.reference.deposit_percentage,
            "deposit_amount_usd": float(self._deposit_for(acc.accepted_fee_total_usd)),
            "currency": "USD",
            "issue_date": effective_issue,
            "due_date": self._due_date_for(effective_issue),
            "payment_terms_code": "NET_15",
            "existing_invoice_reference": existing.invoice_reference if existing else None,
        }

    # ----------------------------- draft builder --------------------------- #
    def _new_draft(
        self,
        acc: AcceptanceBasis,
        bill_to_name: str,
        reference: Optional[str],
        memo: Optional[str],
        issue_date: str,
        replaces: Optional[str],
    ) -> DepositInvoice:
        deposit = self._deposit_for(acc.accepted_fee_total_usd)
        reference_text = reference if reference is not None else (
            f"Deposit 50% {acc.proposal_reference} rev {acc.revision_number}"
        )
        invoice_ref = self._alloc("DINV-", "invoice_seq", self.config.invoices.keys())
        line = InvoiceLine(
            line_number=1,
            description=f"Deposit (50% of accepted fee) - {acc.proposal_reference} rev {acc.revision_number}",
            quantity=1.0,
            unit_amount_usd=float(deposit),
            line_amount_usd=float(deposit),
            account_code=self.config.reference.account_codes[0].code if self.config.reference.account_codes else "200",
            tax_type=self.config.reference.tax_types[0] if self.config.reference.tax_types else "NONE",
        )
        invoice = DepositInvoice(
            invoice_reference=invoice_ref,
            invoice_number=None,
            status="DRAFT",
            proposal_reference=acc.proposal_reference,
            revision_number=acc.revision_number,
            acceptance_reference=acc.acceptance_reference,
            envelope_reference=acc.envelope_reference,
            bill_to_name=bill_to_name,
            currency="USD",
            issue_date=issue_date,
            due_date=self._due_date_for(issue_date),
            payment_terms_code="NET_15",
            deposit_percentage=self.config.reference.deposit_percentage,
            accepted_fee_total_usd=float(self._money(acc.accepted_fee_total_usd)),
            subtotal_usd=float(deposit),
            total_usd=float(deposit),
            amount_paid_usd=0.0,
            amount_due_usd=float(deposit),
            payment_state="UNPAID",
            reference=reference_text,
            memo=memo,
            replaces_invoice_reference=replaces,
            replaced_by_invoice_reference=None,
            void_reason_code=None,
            voided_at=None,
            discard_reason_code=None,
            paid_on_date=None,
            created_at=self.config.current_time,
            created_by=self.config.bookkeeper,
            updated_at=self.config.current_time,
            lines=[line],
        )
        return invoice

    def _draft_issue_date(self, issue_date: Optional[str]) -> str:
        today = self._today()
        proposed = _opt_date(issue_date, "issue_date")
        if proposed is None:
            return today
        if proposed.isoformat() > today:
            raise _BadRequest(
                "ISSUE_DATE_IN_FUTURE",
                f"issue_date {proposed.isoformat()} is later than the current studio local date {today}.",
                "issue_date",
            )
        return proposed.isoformat()

    @tool
    def create_deposit_invoice(
        self,
        acceptance_reference: str,
        bill_to_name: str,
        reference: Optional[str] = None,
        memo: Optional[str] = None,
        issue_date: Optional[str] = None,
    ) -> dict:
        """Open a deposit invoice draft for a signed acceptance at 50% of the accepted fee.

        Every billing gate is applied first: the acceptance must be mirrored, its mirrored state
        valid, its revision the current recorded revision, its accepted fee equal to that revision's
        fee in USD, and no live invoice may already exist for the same proposal revision or
        acceptance. The draft consumes no invoice number and sets the due date to issue_date plus
        15 calendar days.

        Args:
            acceptance_reference: Signed acceptance that authorises the deposit, e.g. ACC-2001.
            bill_to_name: Client business billed, e.g. Meridian Coffee Roasters.
            reference: Free-text reference; defaults to 'Deposit 50% <proposal> rev <revision>'.
            memo: Optional memo printed on the invoice.
            issue_date: Invoice date as YYYY-MM-DD, not later than the current studio local date;
                defaults to today in America/New_York.

        Returns:
            dict: invoice holding the draft with invoice_reference, status DRAFT, amounts, issue and
            due dates, its single line and an empty payments array; pass invoice_reference to
            issue_deposit_invoice when the money is confirmed.
        """
        try:
            acc_ref = _req_str(acceptance_reference, "acceptance_reference")
            bill_to = _req_str(bill_to_name, "bill_to_name")
            ref_text = _opt_str(reference, "reference")
            memo_text = _opt_str(memo, "memo")
            issue = self._draft_issue_date(issue_date)
        except _BadRequest as exc:
            return self._err(exc.code, exc.message, exc.field)

        acc = self.config.acceptances.get(acc_ref)
        if acc is None:
            return self._err("ACCEPTANCE_NOT_FOUND", f"No acceptance mirrored for {acc_ref}.", "acceptance_reference")
        eligibility = self._eligibility(acc)
        if not eligibility["eligible"]:
            return self._err(eligibility["blocking_code"], eligibility["message"], "acceptance_reference")

        invoice = self._new_draft(acc, bill_to, ref_text, memo_text, issue, None)
        self.config.invoices[invoice.invoice_reference] = invoice
        self._audit(
            "INVOICE_DRAFT_CREATED",
            "invoice",
            invoice.invoice_reference,
            {},
            {
                "status": "DRAFT",
                "acceptance_reference": acc.acceptance_reference,
                "proposal_reference": acc.proposal_reference,
                "revision_number": acc.revision_number,
                "total_usd": invoice.total_usd,
                "issue_date": invoice.issue_date,
                "due_date": invoice.due_date,
            },
        )
        return {"invoice": self._invoice_payload(invoice)}

    @tool
    def update_deposit_invoice(
        self,
        invoice_reference: str,
        bill_to_name: Optional[str] = None,
        reference: Optional[str] = None,
        memo: Optional[str] = None,
        issue_date: Optional[str] = None,
    ) -> dict:
        """Correct the bill-to party, reference, memo or (on a draft) the issue date of an invoice.

        Only supplied values that differ are applied, and one audit event records the before and
        after values. On an ISSUED or PAID invoice the issue date and every amount are immutable: a
        money change is a void plus re-issue. Terminal VOIDED and DISCARDED invoices cannot be
        corrected.

        Args:
            invoice_reference: Invoice to correct, e.g. DINV-0001.
            bill_to_name: Corrected client business name.
            reference: Corrected free-text invoice reference.
            memo: Corrected memo.
            issue_date: Corrected invoice date as YYYY-MM-DD, draft only; due_date is recomputed as
                issue_date plus 15 calendar days.

        Returns:
            dict: invoice with the corrected record and changed_fields naming each field that moved;
            an unchanged call returns changed_fields empty.
        """
        try:
            inv_ref = _req_str(invoice_reference, "invoice_reference")
            new_bill = _opt_str(bill_to_name, "bill_to_name")
            new_ref = _opt_str(reference, "reference")
            new_memo = _opt_str(memo, "memo")
        except _BadRequest as exc:
            return self._err(exc.code, exc.message, exc.field)
        invoice = self.config.invoices.get(inv_ref)
        if invoice is None:
            return self._err("INVOICE_NOT_FOUND", f"No invoice for {inv_ref}.", "invoice_reference")
        if invoice.status in ("VOIDED", "DISCARDED"):
            return self._err(
                "INVOICE_TERMINAL",
                f"{inv_ref} is {invoice.status} and immutable; raise a new invoice instead.",
                "invoice_reference",
            )

        try:
            new_issue = None
            if issue_date is not None:
                parsed = _req_date(issue_date, "issue_date")
                today = self._today()
                if parsed.isoformat() > today:
                    raise _BadRequest(
                        "ISSUE_DATE_IN_FUTURE",
                        f"issue_date {parsed.isoformat()} is later than the current studio local date {today}.",
                        "issue_date",
                    )
                new_issue = parsed.isoformat()
                if invoice.status in ("ISSUED", "PAID") and new_issue != invoice.issue_date:
                    raise _BadRequest(
                        "AMOUNTS_IMMUTABLE_AFTER_ISSUE",
                        f"issue_date cannot be changed once the invoice is {invoice.status}; void and re-issue instead.",
                        "issue_date",
                    )
            if new_bill is not None and not new_bill.strip():
                raise _BadRequest("INVALID_ARGUMENT", "bill_to_name must not be blank.", "bill_to_name")
        except _BadRequest as exc:
            return self._err(exc.code, exc.message, exc.field)

        before = {}
        after = {}
        if new_bill is not None and new_bill != invoice.bill_to_name:
            before["bill_to_name"] = invoice.bill_to_name
            after["bill_to_name"] = new_bill
            invoice.bill_to_name = new_bill
        if new_ref is not None and new_ref != invoice.reference:
            before["reference"] = invoice.reference
            after["reference"] = new_ref
            invoice.reference = new_ref
        if new_memo is not None and new_memo != invoice.memo:
            before["memo"] = invoice.memo
            after["memo"] = new_memo
            invoice.memo = new_memo
        if new_issue is not None and new_issue != invoice.issue_date:
            before["issue_date"] = invoice.issue_date
            before["due_date"] = invoice.due_date
            invoice.issue_date = new_issue
            invoice.due_date = self._due_date_for(new_issue)
            after["issue_date"] = invoice.issue_date
            after["due_date"] = invoice.due_date

        if not before:
            return {"invoice": self._invoice_payload(invoice), "changed_fields": []}

        invoice.updated_at = self.config.current_time
        self._audit("INVOICE_CORRECTED", "invoice", inv_ref, before, after)
        return {"invoice": self._invoice_payload(invoice), "changed_fields": list(after.keys())}

    @tool
    def discard_deposit_invoice(
        self,
        invoice_reference: str,
        discard_reason_code: Literal["DRAFT_IN_ERROR", "SUPERSEDED_BEFORE_ISSUE"],
    ) -> dict:
        """Retire a never-issued draft, freeing its acceptance for a fresh draft.

        The discarded record keeps its line and stays readable; it never held an invoice number, so
        nothing is consumed or released. An issued, paid or already retired invoice is refused.

        Args:
            invoice_reference: Draft to discard, e.g. DINV-0001.
            discard_reason_code: DRAFT_IN_ERROR or SUPERSEDED_BEFORE_ISSUE, from get_reference_data.

        Returns:
            dict: invoice showing status DISCARDED, the discard_reason_code and amount_due_usd 0,
            with its line and payments intact.
        """
        try:
            inv_ref = _req_str(invoice_reference, "invoice_reference")
            reason = _choice(discard_reason_code, "discard_reason_code", DISCARD_REASON_CODES, "INVALID_DISCARD_REASON")
        except _BadRequest as exc:
            return self._err(exc.code, exc.message, exc.field)
        invoice = self.config.invoices.get(inv_ref)
        if invoice is None:
            return self._err("INVOICE_NOT_FOUND", f"No invoice for {inv_ref}.", "invoice_reference")
        if invoice.status != "DRAFT":
            return self._err(
                "INVOICE_NOT_DRAFT",
                f"{inv_ref} is {invoice.status}; only a draft can be discarded.",
                "invoice_reference",
            )
        before = {"status": invoice.status, "amount_due_usd": invoice.amount_due_usd}
        invoice.status = "DISCARDED"
        invoice.discard_reason_code = reason
        invoice.amount_due_usd = 0.0
        invoice.updated_at = self.config.current_time
        self._audit(
            "INVOICE_DISCARDED",
            "invoice",
            inv_ref,
            before,
            {"status": "DISCARDED", "discard_reason_code": reason, "amount_due_usd": 0.0},
        )
        return {"invoice": self._invoice_payload(invoice)}

    @tool
    def issue_deposit_invoice(self, invoice_reference: str) -> dict:
        """Issue a reviewed draft: re-check the gates, consume the next invoice number, make it payable.

        The billing gates are re-applied against current records, so a draft whose revision was
        superseded or whose acceptance is no longer valid is refused. Issue is the only transition
        that consumes an invoice number, which is never reused even after a later void.

        Args:
            invoice_reference: Draft to issue, e.g. DINV-0001, from create_deposit_invoice or
                list_invoices.

        Returns:
            dict: invoice with invoice_number, status ISSUED, issue_date, the Net 15 due_date,
            total_usd, amount_due_usd and payment_state for StudioFloor to read.
        """
        try:
            inv_ref = _req_str(invoice_reference, "invoice_reference")
        except _BadRequest as exc:
            return self._err(exc.code, exc.message, exc.field)
        invoice = self.config.invoices.get(inv_ref)
        if invoice is None:
            return self._err("INVOICE_NOT_FOUND", f"No invoice for {inv_ref}.", "invoice_reference")
        if invoice.status != "DRAFT":
            return self._err(
                "INVOICE_NOT_DRAFT",
                f"{inv_ref} is {invoice.status}; only a draft can be issued.",
                "invoice_reference",
            )
        acc = self.config.acceptances.get(invoice.acceptance_reference)
        if acc is None:
            return self._err(
                "ACCEPTANCE_NOT_FOUND",
                f"No acceptance mirrored for {invoice.acceptance_reference}.",
                "invoice_reference",
            )
        eligibility = self._eligibility(acc, exclude=inv_ref)
        if not eligibility["eligible"]:
            return self._err(eligibility["blocking_code"], eligibility["message"], "invoice_reference")
        if self._money(acc.accepted_fee_total_usd) != self._money(invoice.accepted_fee_total_usd):
            return self._err(
                "AMOUNTS_IMMUTABLE_AFTER_ISSUE",
                f"The accepted fee for {acc.acceptance_reference} changed to "
                f"{self._money(acc.accepted_fee_total_usd)}; discard this draft and raise a new one.",
                "invoice_reference",
            )

        invoice.invoice_number = self._alloc("INV-", "invoice_number_seq", [
            inv.invoice_number for inv in self.config.invoices.values() if inv.invoice_number
        ])
        invoice.status = "ISSUED"
        invoice.due_date = self._due_date_for(invoice.issue_date)
        invoice.amount_paid_usd = 0.0
        invoice.amount_due_usd = float(self._money(invoice.total_usd))
        invoice.payment_state = "UNPAID"
        invoice.updated_at = self.config.current_time
        self._audit(
            "INVOICE_ISSUED",
            "invoice",
            inv_ref,
            {"status": "DRAFT", "invoice_number": None},
            {
                "status": "ISSUED",
                "invoice_number": invoice.invoice_number,
                "issue_date": invoice.issue_date,
                "due_date": invoice.due_date,
                "amount_due_usd": invoice.amount_due_usd,
            },
        )
        return {"invoice": self._invoice_payload(invoice)}

    @tool
    def void_deposit_invoice(
        self,
        invoice_reference: str,
        void_reason_code: Literal[
            "SCOPE_CHANGE_SUPERSEDED_REVISION",
            "WRONG_REVISION_KEYED",
            "WRONG_AMOUNT_KEYED",
            "ACCEPTANCE_INVALIDATED",
            "DUPLICATE_INVOICE",
            "CLIENT_WITHDREW",
        ],
    ) -> dict:
        """Retire an issued deposit invoice, typically because a scope change superseded its revision.

        Only an ISSUED invoice with no money applied can be voided. An invoice that has an applied
        payment must first have that payment reversed, even when it is already fully paid. The
        consumed invoice number is never reused and the voided record keeps its line, payments,
        reason and timestamp.

        Args:
            invoice_reference: Issued invoice to void, e.g. DINV-0001.
            void_reason_code: SCOPE_CHANGE_SUPERSEDED_REVISION, WRONG_REVISION_KEYED,
                WRONG_AMOUNT_KEYED, ACCEPTANCE_INVALIDATED, DUPLICATE_INVOICE or CLIENT_WITHDREW,
                from get_reference_data.

        Returns:
            dict: invoice with status VOIDED, void_reason_code, voided_at, amount_due_usd 0 and its
            lines and payments intact; call reissue_deposit_invoice to open the replacement.
        """
        try:
            inv_ref = _req_str(invoice_reference, "invoice_reference")
            reason = _choice(void_reason_code, "void_reason_code", VOID_REASON_CODES, "INVALID_VOID_REASON")
        except _BadRequest as exc:
            return self._err(exc.code, exc.message, exc.field)
        invoice = self.config.invoices.get(inv_ref)
        if invoice is None:
            return self._err("INVOICE_NOT_FOUND", f"No invoice for {inv_ref}.", "invoice_reference")
        if invoice.status == "VOIDED":
            return self._err("INVOICE_ALREADY_VOIDED", f"{inv_ref} is already voided.", "invoice_reference")
        if invoice.status == "DRAFT":
            return self._err(
                "INVOICE_NOT_ISSUED_DISCARD_INSTEAD",
                f"{inv_ref} is DRAFT; discard it with discard_deposit_invoice instead of voiding.",
                "invoice_reference",
            )
        if invoice.status == "DISCARDED":
            return self._err(
                "INVOICE_TERMINAL",
                f"{inv_ref} is DISCARDED and immutable.",
                "invoice_reference",
            )
        applied = [p for p in self._payments_for(inv_ref) if p.status == "applied"]
        if applied or self._money(invoice.amount_paid_usd) > Decimal("0"):
            refs = ", ".join(p.payment_reference for p in applied) or "recorded payments"
            return self._err(
                "PAYMENT_APPLIED_REVERSAL_REQUIRED",
                f"{invoice.invoice_number or inv_ref} has applied payments {refs}; reverse them with "
                f"reverse_payment before voiding.",
                "invoice_reference",
            )
        if invoice.status != "ISSUED":
            return self._err(
                "INVOICE_NOT_ISSUED",
                f"{inv_ref} is {invoice.status}; only an issued invoice can be voided.",
                "invoice_reference",
            )

        voided_at = self._local_instant(self._now())
        before = {"status": invoice.status, "amount_due_usd": invoice.amount_due_usd}
        invoice.status = "VOIDED"
        invoice.void_reason_code = reason
        invoice.voided_at = voided_at
        invoice.amount_due_usd = 0.0
        invoice.updated_at = self.config.current_time
        self._audit(
            "INVOICE_VOIDED",
            "invoice",
            inv_ref,
            before,
            {
                "status": "VOIDED",
                "void_reason_code": reason,
                "voided_at": voided_at,
                "amount_due_usd": 0.0,
            },
        )
        return {"invoice": self._invoice_payload(invoice)}

    @tool
    def reissue_deposit_invoice(
        self,
        voided_invoice_reference: str,
        acceptance_reference: str,
        bill_to_name: str,
        reference: Optional[str] = None,
        memo: Optional[str] = None,
        issue_date: Optional[str] = None,
    ) -> dict:
        """Open a replacement draft against a named acceptance after a void, linking both records.

        The named acceptance must pass every billing gate, so the replacement normally rests on the
        newer revision's acceptance. The voided invoice keeps its number, line and reason and gains
        the replacement link; the new draft holds no invoice number until it is issued.

        Args:
            voided_invoice_reference: VOIDED invoice being replaced, e.g. DINV-0001.
            acceptance_reference: Acceptance that authorises the replacement, e.g. ACC-2002.
            bill_to_name: Client business billed on the replacement.
            reference: Free-text reference; defaults to 'Deposit 50% <proposal> rev <revision>'.
            memo: Optional memo printed on the replacement.
            issue_date: Invoice date as YYYY-MM-DD, not later than the current studio local date;
                defaults to today in America/New_York.

        Returns:
            dict: invoice with the new DRAFT and replaces_invoice_reference set, plus replaced_invoice
            showing the voided record's status and replaced_by_invoice_reference.
        """
        try:
            old_ref = _req_str(voided_invoice_reference, "voided_invoice_reference")
            acc_ref = _req_str(acceptance_reference, "acceptance_reference")
            bill_to = _req_str(bill_to_name, "bill_to_name")
            ref_text = _opt_str(reference, "reference")
            memo_text = _opt_str(memo, "memo")
            issue = self._draft_issue_date(issue_date)
        except _BadRequest as exc:
            return self._err(exc.code, exc.message, exc.field)
        prior = self.config.invoices.get(old_ref)
        if prior is None:
            return self._err("INVOICE_NOT_FOUND", f"No invoice for {old_ref}.", "voided_invoice_reference")
        if prior.status != "VOIDED":
            return self._err(
                "INVOICE_NOT_VOIDED",
                f"{old_ref} is {prior.status}; only a voided invoice can be reissued.",
                "voided_invoice_reference",
            )
        if prior.replaced_by_invoice_reference:
            return self._err(
                "ALREADY_REPLACED",
                f"{old_ref} was already replaced by {prior.replaced_by_invoice_reference}.",
                "voided_invoice_reference",
            )
        acc = self.config.acceptances.get(acc_ref)
        if acc is None:
            return self._err("ACCEPTANCE_NOT_FOUND", f"No acceptance mirrored for {acc_ref}.", "acceptance_reference")
        eligibility = self._eligibility(acc)
        if not eligibility["eligible"]:
            return self._err(eligibility["blocking_code"], eligibility["message"], "acceptance_reference")

        invoice = self._new_draft(acc, bill_to, ref_text, memo_text, issue, old_ref)
        self.config.invoices[invoice.invoice_reference] = invoice
        prior.replaced_by_invoice_reference = invoice.invoice_reference
        prior.updated_at = self.config.current_time
        self._audit(
            "INVOICE_REISSUED",
            "invoice",
            old_ref,
            {"replaced_by_invoice_reference": None},
            {"replaced_by_invoice_reference": invoice.invoice_reference},
        )
        self._audit(
            "INVOICE_DRAFT_CREATED",
            "invoice",
            invoice.invoice_reference,
            {},
            {
                "status": "DRAFT",
                "acceptance_reference": acc.acceptance_reference,
                "proposal_reference": acc.proposal_reference,
                "revision_number": acc.revision_number,
                "total_usd": invoice.total_usd,
                "issue_date": invoice.issue_date,
                "due_date": invoice.due_date,
                "replaces_invoice_reference": old_ref,
            },
        )
        return {
            "invoice": self._invoice_payload(invoice),
            "replaced_invoice": {
                "invoice_reference": prior.invoice_reference,
                "status": prior.status,
                "replaced_by_invoice_reference": prior.replaced_by_invoice_reference,
            },
        }

    # ----------------------------- settlement ------------------------------- #
    def _recompute(self, invoice: DepositInvoice) -> None:
        applied = self._applied_total(invoice.invoice_reference)
        invoice.amount_paid_usd = float(applied)
        total = self._money(invoice.total_usd)
        if invoice.status in ("VOIDED", "DISCARDED"):
            invoice.amount_due_usd = 0.0
            return
        due = (total - applied).quantize(CENT, rounding=ROUND_HALF_UP)
        if due < Decimal("0"):
            due = Decimal("0")
        invoice.amount_due_usd = float(due)
        if applied <= Decimal("0"):
            invoice.payment_state = "UNPAID"
        elif applied < total:
            invoice.payment_state = "PARTIALLY_PAID"
        else:
            invoice.payment_state = "PAID"

    @tool
    def record_payment(
        self,
        invoice_reference: str,
        amount_usd: float,
        received_at: Instant,
        method_code: Literal["BANK_TRANSFER", "CHEQUE", "CARD", "CASH"],
        bank_reference: str,
    ) -> dict:
        """Record money received against an issued deposit invoice and recompute its balance.

        The amount must be positive, at most the amount still due, and the receipt instant must fall
        between the invoice issue date and the current time. A full settlement sets the invoice to
        PAID with a paid-on date; a partial payment leaves it ISSUED with payment state
        PARTIALLY_PAID. Voided, discarded and unissued invoices are refused.

        Args:
            invoice_reference: Issued invoice receiving the money, e.g. DINV-0001.
            amount_usd: Amount received in USD with at most 2 decimals, greater than 0 and no more
                than the current amount due.
            received_at: Instant the funds were received, studio local time with offset, e.g.
                2026-07-24T09:40:00-04:00.
            method_code: BANK_TRANSFER, CHEQUE, CARD or CASH, from get_reference_data.
            bank_reference: Bank or cheque reference, unique among applied payments on this invoice,
                e.g. ACH-88213.

        Returns:
            dict: invoice with its payments array, amount_paid_usd, amount_due_usd, payment_state,
            status and paid_on_date once fully settled; the new payment_reference identifies the row.
        """
        try:
            inv_ref = _req_str(invoice_reference, "invoice_reference")
            amount = _req_money(amount_usd, "amount_usd")
            if amount <= Decimal("0"):
                raise _BadRequest("INVALID_AMOUNT", "amount_usd must be greater than zero.", "amount_usd")
            moment = _req_instant(received_at, "received_at")
            method = _choice(method_code, "method_code", PAYMENT_METHOD_CODES, "INVALID_PAYMENT_METHOD")
            bank_ref = _req_str(bank_reference, "bank_reference")
        except _BadRequest as exc:
            return self._err(exc.code, exc.message, exc.field)
        invoice = self.config.invoices.get(inv_ref)
        if invoice is None:
            return self._err("INVOICE_NOT_FOUND", f"No invoice for {inv_ref}.", "invoice_reference")
        if invoice.status in ("VOIDED", "DISCARDED"):
            return self._err(
                "INVOICE_TERMINAL",
                f"{inv_ref} is {invoice.status} and cannot receive payments.",
                "invoice_reference",
            )
        if invoice.status == "DRAFT":
            return self._err(
                "INVOICE_NOT_ISSUED",
                f"{inv_ref} is DRAFT; issue it before recording a payment.",
                "invoice_reference",
            )
        due = self._money(invoice.amount_due_usd)
        if amount > due:
            return self._err(
                "AMOUNT_EXCEEDS_BALANCE",
                f"amount_usd {amount} exceeds the amount due {due} on {invoice.invoice_number or inv_ref}.",
                "amount_usd",
            )
        if moment > self._now():
            return self._err(
                "RECEIVED_AT_IN_FUTURE",
                f"received_at {received_at} is later than the current time {self.config.current_time}.",
                "received_at",
            )
        if self._local_date_of(moment) < invoice.issue_date:
            return self._err(
                "RECEIVED_BEFORE_ISSUE",
                f"received_at {received_at} precedes the invoice issue_date {invoice.issue_date}.",
                "received_at",
            )
        for existing in self._payments_for(inv_ref):
            if existing.status == "applied" and existing.bank_reference == bank_ref:
                return self._err(
                    "DUPLICATE_BANK_REFERENCE",
                    f"bank_reference {bank_ref!r} is already applied as {existing.payment_reference} on {inv_ref}.",
                    "bank_reference",
                )

        payment_ref = self._alloc("PAY-", "payment_seq", self.config.payments.keys())
        payment = PaymentRecord(
            payment_reference=payment_ref,
            invoice_reference=inv_ref,
            amount_usd=float(amount),
            received_at=received_at,
            method_code=method,
            bank_reference=bank_ref,
            status="applied",
            reversed_at=None,
            reversal_reason_code=None,
        )
        self.config.payments[payment_ref] = payment
        before_status = invoice.status
        before_state = invoice.payment_state
        before_due = invoice.amount_due_usd
        self._recompute(invoice)
        if invoice.payment_state == "PAID":
            invoice.status = "PAID"
            invoice.paid_on_date = self._local_date_of(moment)
        else:
            invoice.status = "ISSUED"
            invoice.paid_on_date = None
        invoice.updated_at = self.config.current_time
        self._audit(
            "PAYMENT_RECORDED",
            "payment",
            payment_ref,
            {"invoice_status": before_status, "payment_state": before_state, "amount_due_usd": before_due},
            {
                "invoice_reference": inv_ref,
                "amount_usd": float(amount),
                "invoice_status": invoice.status,
                "payment_state": invoice.payment_state,
                "amount_due_usd": invoice.amount_due_usd,
                "bank_reference": bank_ref,
            },
        )
        return {"invoice": self._invoice_payload(invoice)}

    @tool
    def reverse_payment(
        self,
        invoice_reference: str,
        payment_reference: str,
        reversal_reason_code: Literal["APPLIED_TO_WRONG_INVOICE", "FUNDS_RETURNED", "DUPLICATE_PAYMENT"],
    ) -> dict:
        """Retire an applied payment so its contribution no longer counts toward the invoice balance.

        A fully paid invoice returns to ISSUED with payment state UNPAID and its paid-on date cleared,
        and the amount due is restored. The reversed payment keeps its amount, receipt instant and
        bank reference for audit. This is the required step before voiding an invoice that had money
        applied.

        Args:
            invoice_reference: Invoice the payment sits on, e.g. DINV-0001.
            payment_reference: Applied payment to reverse, e.g. PAY-0001, from get_invoice.
            reversal_reason_code: APPLIED_TO_WRONG_INVOICE, FUNDS_RETURNED or DUPLICATE_PAYMENT,
                from get_reference_data.

        Returns:
            dict: invoice with the payment now marked reversed (reversed_at, reversal_reason_code) and
            the recomputed amount_paid_usd, amount_due_usd, payment_state, status and paid_on_date.
        """
        try:
            inv_ref = _req_str(invoice_reference, "invoice_reference")
            pay_ref = _req_str(payment_reference, "payment_reference")
            reason = _choice(
                reversal_reason_code, "reversal_reason_code", REVERSAL_REASON_CODES, "INVALID_REVERSAL_REASON"
            )
        except _BadRequest as exc:
            return self._err(exc.code, exc.message, exc.field)
        invoice = self.config.invoices.get(inv_ref)
        if invoice is None:
            return self._err("INVOICE_NOT_FOUND", f"No invoice for {inv_ref}.", "invoice_reference")
        payment = self.config.payments.get(pay_ref)
        if payment is None or payment.invoice_reference != inv_ref:
            return self._err(
                "PAYMENT_NOT_FOUND",
                f"No payment {pay_ref} on {inv_ref}.",
                "payment_reference",
            )
        if payment.status != "applied":
            return self._err(
                "PAYMENT_ALREADY_REVERSED",
                f"{pay_ref} is already reversed.",
                "payment_reference",
            )

        reversed_at = self._local_instant(self._now())
        payment.status = "reversed"
        payment.reversed_at = reversed_at
        payment.reversal_reason_code = reason
        before_status = invoice.status
        before_state = invoice.payment_state
        self._recompute(invoice)
        if invoice.status in ("VOIDED", "DISCARDED"):
            invoice.amount_due_usd = 0.0
        elif invoice.payment_state == "PAID":
            invoice.status = "PAID"
        else:
            invoice.status = "ISSUED"
            invoice.paid_on_date = None
        invoice.updated_at = self.config.current_time
        self._audit(
            "PAYMENT_REVERSED",
            "payment",
            pay_ref,
            {"status": "applied", "invoice_status": before_status, "payment_state": before_state},
            {
                "status": "reversed",
                "reversal_reason_code": reason,
                "reversed_at": reversed_at,
                "invoice_status": invoice.status,
                "payment_state": invoice.payment_state,
                "amount_due_usd": invoice.amount_due_usd,
            },
        )
        return {"invoice": self._invoice_payload(invoice)}

    # ----------------------------- readbacks -------------------------------- #
    @tool
    def list_invoices(
        self,
        proposal_reference: Optional[str] = None,
        revision_number: Optional[int] = None,
        status: Optional[Literal["DRAFT", "ISSUED", "PAID", "VOIDED", "DISCARDED"]] = None,
        payment_state: Optional[Literal["UNPAID", "PARTIALLY_PAID", "PAID"]] = None,
        limit: int = 25,
        offset: int = 0,
    ) -> dict:
        """List deposit invoices newest-created first with each one's money and supersession verdict.

        Terminal VOIDED and DISCARDED rows are included unless filtered out, so the void and
        replacement chain stays visible. revision_current, supersession_state and is_overdue are
        derived now from the stored revision standings and the studio clock, never persisted.

        Args:
            proposal_reference: Restrict to one proposal, e.g. PROP-1001.
            revision_number: Restrict to one proposal revision number.
            status: Restrict to one status: DRAFT, ISSUED, PAID, VOIDED or DISCARDED.
            payment_state: Restrict to one payment state: UNPAID, PARTIALLY_PAID or PAID.
            limit: Page size, 1-100; default 25.
            offset: Rows to skip; default 0.

        Returns:
            dict: invoices rows with invoice_reference, invoice_number, status, amounts, issue and due
            dates, payment_state, replacement links and the derived verdict, plus total, limit and
            offset for paging.
        """
        try:
            page_limit = _req_int(limit, "limit", 1)
            if page_limit > 100:
                raise _BadRequest("INVALID_PAGE_WINDOW", "limit must be between 1 and 100.", "limit")
            page_offset = _req_int(offset, "offset", 0)
            prop = _opt_str(proposal_reference, "proposal_reference")
            rev = _opt_int(revision_number, "revision_number", 1)
            want_status = None
            if status is not None:
                want_status = _choice(status, "status", INVOICE_STATUSES, "INVALID_FILTER")
            want_state = None
            if payment_state is not None:
                want_state = _choice(payment_state, "payment_state", PAYMENT_STATES, "INVALID_FILTER")
        except _BadRequest as exc:
            return self._err(exc.code, exc.message, exc.field)

        rows = []
        for inv in sorted(
            self.config.invoices.values(),
            key=lambda i: (i.created_at, i.invoice_reference),
            reverse=True,
        ):
            if prop is not None and inv.proposal_reference != prop:
                continue
            if rev is not None and inv.revision_number != rev:
                continue
            if want_status is not None and inv.status != want_status:
                continue
            if want_state is not None and inv.payment_state != want_state:
                continue
            verdict = self._verdict(inv)
            rows.append(
                {
                    "invoice_reference": inv.invoice_reference,
                    "invoice_number": inv.invoice_number,
                    "status": inv.status,
                    "proposal_reference": inv.proposal_reference,
                    "revision_number": inv.revision_number,
                    "acceptance_reference": inv.acceptance_reference,
                    "bill_to_name": inv.bill_to_name,
                    "currency": inv.currency,
                    "issue_date": inv.issue_date,
                    "due_date": inv.due_date,
                    "total_usd": inv.total_usd,
                    "amount_paid_usd": inv.amount_paid_usd,
                    "amount_due_usd": inv.amount_due_usd,
                    "payment_state": inv.payment_state,
                    "replaces_invoice_reference": inv.replaces_invoice_reference,
                    "replaced_by_invoice_reference": inv.replaced_by_invoice_reference,
                    "revision_current": verdict["revision_current"],
                    "supersession_state": verdict["supersession_state"],
                    "is_overdue": verdict["is_overdue"],
                }
            )
        return {
            "invoices": rows[page_offset: page_offset + page_limit],
            "total": len(rows),
            "limit": page_limit,
            "offset": page_offset,
        }

    @tool
    def get_invoice(self, invoice_reference: str) -> dict:
        """Read one deposit invoice end to end with its lines, payments and standing verdict.

        The invoice binding, amounts, dates, void or discard reason and replacement chain are all
        returned, and every payment is included even after reversal. The verdict is computed on read:
        whether the billed revision is still current, whether the invoice is overdue, and which
        blocking code applies. Nothing is written.

        Args:
            invoice_reference: Invoice to read, e.g. DINV-0001, from list_invoices or a create or
                reissue call.

        Returns:
            dict: invoice with lines and payments arrays plus verdict (revision_current,
            current_revision_number, supersession_state, is_overdue, blocking_code) for the deposit
            status readback.
        """
        try:
            inv_ref = _req_str(invoice_reference, "invoice_reference")
        except _BadRequest as exc:
            return self._err(exc.code, exc.message, exc.field)
        invoice = self.config.invoices.get(inv_ref)
        if invoice is None:
            return self._err("INVOICE_NOT_FOUND", f"No invoice for {inv_ref}.", "invoice_reference")
        return {"invoice": self._invoice_payload(invoice), "verdict": self._verdict(invoice)}

    @tool
    def list_audit_events(
        self,
        subject_type: Optional[Literal["acceptance", "revision_standing", "invoice", "payment"]] = None,
        subject_reference: Optional[str] = None,
        event_type: Optional[str] = None,
        limit: int = 50,
        offset: int = 0,
    ) -> dict:
        """Read the append-only audit trail of every write with its before and after values.

        Use this to verify a mirror correction, a corrected bill-to name, a void, a re-issue or a
        payment reversal after the fact. Events are never updated or deleted.

        Args:
            subject_type: Restrict to one record class: acceptance, revision_standing, invoice or
                payment.
            subject_reference: Restrict to one record identity, e.g. DINV-0001, ACC-2001, PAY-0001.
            event_type: Restrict to one event type, e.g. INVOICE_VOIDED or PAYMENT_REVERSED.
            limit: Page size, 1-100; default 50.
            offset: Rows to skip; default 0.

        Returns:
            dict: events in append order with event_id, occurred_at, actor, event_type, subject_type,
            subject_reference and before/after objects, plus total, limit and offset for paging.
        """
        try:
            page_limit = _req_int(limit, "limit", 1)
            if page_limit > 100:
                raise _BadRequest("INVALID_PAGE_WINDOW", "limit must be between 1 and 100.", "limit")
            page_offset = _req_int(offset, "offset", 0)
            want_type = None
            if subject_type is not None:
                want_type = _choice(
                    subject_type,
                    "subject_type",
                    ("acceptance", "revision_standing", "invoice", "payment"),
                    "INVALID_SUBJECT_TYPE",
                )
            want_ref = _opt_str(subject_reference, "subject_reference")
            want_event = _opt_str(event_type, "event_type")
        except _BadRequest as exc:
            return self._err(exc.code, exc.message, exc.field)

        rows = []
        for event in sorted(self.config.audit_events.values(), key=lambda e: e.event_id):
            if want_type is not None and event.subject_type != want_type:
                continue
            if want_ref is not None and event.subject_reference != want_ref:
                continue
            if want_event is not None and event.event_type != want_event:
                continue
            rows.append(
                {
                    "event_id": event.event_id,
                    "occurred_at": event.occurred_at,
                    "actor": event.actor,
                    "event_type": event.event_type,
                    "subject_type": event.subject_type,
                    "subject_reference": event.subject_reference,
                    "before": dict(event.before),
                    "after": dict(event.after),
                }
            )
        return {
            "events": rows[page_offset: page_offset + page_limit],
            "total": len(rows),
            "limit": page_limit,
            "offset": page_offset,
        }


DATABASE_SCHEMA = [
    InvoiceLine,
    PaymentRecord,
    AuditEvent,
    AcceptanceBasis,
    ProposalRevisionStanding,
    DepositInvoice,
    PaymentTerm,
    AccountCode,
    ReferenceCatalog,
    InvoiceDeskState,
]

TOOL_CLASS = InvoiceDesk
