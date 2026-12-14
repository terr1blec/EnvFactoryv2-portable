"""CardGuard: the household treasurer's card-protection desk.

Freezes, unfreezes and blocks the two Maplewood household cards and owns the
billing-dispute lifecycle for one CardBook card transaction at a time.
"""

from __future__ import annotations

import calendar
import math
from datetime import date, datetime, timedelta, timezone
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from typing import Annotated, Dict, List, Literal, Optional

from pydantic import BaseModel, Field

from src.utils.decorator import tool


# --------------------------------------------------------------------------
# Constants and catalogs
# --------------------------------------------------------------------------

CURRENCY = "USD"
TIMEZONE = "America/Chicago"
LOCAL_OFFSET = timedelta(hours=-5)  # CDT on the shared opening instant
CYCLE_CLOSE_DAY = 18
NOTICE_WINDOW_DAYS = 60
ACKNOWLEDGEMENT_DAYS = 30
RESOLUTION_MAX_DAYS = 90
RESOLUTION_BILLING_CYCLES = 2

CARD_STATUSES = ["ACTIVE", "FROZEN", "BLOCKED"]
FREEZE_REASON_CODES = [
    "SUSPECTED_FRAUD",
    "CARD_NOT_RECOGNIZED_CHARGE",
    "CARD_MISPLACED",
    "TRAVEL_LOCK",
    "HOUSEHOLD_REQUEST",
    "OTHER",
]
UNFREEZE_REASON_CODES = [
    "CHARGE_EXPLAINED",
    "CARD_FOUND",
    "FALSE_ALARM",
    "TRAVEL_COMPLETE",
    "MISTAKEN_CARD",
    "OTHER",
]
BLOCK_REASON_CODES = ["LOST", "STOLEN", "FRAUD", "CARD_NOT_RECEIVED", "OTHER"]
CLOSE_REASON_CODES = [
    "WITHDRAWN_BY_TREASURER",
    "MISTAKEN_TRANSACTION",
    "MISTAKEN_AMOUNT",
    "DUPLICATE_DISPUTE",
    "MERCHANT_CREDIT_RECEIVED",
    "RESOLVED_INFORMALLY",
    "DEADLINE_PASSED",
    "OTHER",
]
EVIDENCE_KINDS = [
    "RECEIPT",
    "STATEMENT_COPY",
    "MERCHANT_CORRESPONDENCE",
    "CANCELLATION_POLICY",
    "RETURN_POLICY",
    "SHIPPING_TRACKING",
    "WRITTEN_EXPLANATION",
    "OTHER",
]
DISPUTE_STATUSES = ["UNSUBMITTED", "SUBMITTED", "WON", "LOST", "CLOSED"]
DEADLINE_STATES = [
    "NOTICE_WINDOW_OPEN",
    "NOTICE_DEADLINE_PASSED",
    "WITHIN_RESOLUTION_WINDOW",
    "RESOLUTION_OVERDUE",
    "TERMINAL",
]
LIVE_DISPUTE_STATUSES = ["UNSUBMITTED", "SUBMITTED"]

DISPUTE_REASON_CATALOG = [
    {
        "reason_code": "NOT_RECOGNIZED",
        "label": "Charge not recognized",
        "network_category": "FRAUD",
        "reg_z_basis": "UNAUTHORIZED_USE",
    },
    {
        "reason_code": "DUPLICATE_CHARGE",
        "label": "Charged twice for one purchase",
        "network_category": "PROCESSING_ERROR",
        "reg_z_basis": "BILLING_ERROR",
    },
    {
        "reason_code": "INCORRECT_AMOUNT",
        "label": "Amount differs from what I agreed",
        "network_category": "PROCESSING_ERROR",
        "reg_z_basis": "BILLING_ERROR",
    },
    {
        "reason_code": "GOODS_NOT_RECEIVED",
        "label": "Goods or services not received",
        "network_category": "PROCESSING_ERROR",
        "reg_z_basis": "BILLING_ERROR",
    },
    {
        "reason_code": "GOODS_NOT_AS_DESCRIBED",
        "label": "Goods or services not as described",
        "network_category": "PROCESSING_ERROR",
        "reg_z_basis": "BILLING_ERROR",
    },
    {
        "reason_code": "CANCELLED_SUBSCRIPTION",
        "label": "Charged after cancellation",
        "network_category": "AUTHORIZATION",
        "reg_z_basis": "BILLING_ERROR",
    },
    {
        "reason_code": "CREDIT_NOT_PROCESSED",
        "label": "Returned item, credit not received",
        "network_category": "PROCESSING_ERROR",
        "reg_z_basis": "BILLING_ERROR",
    },
    {
        "reason_code": "OTHER",
        "label": "Other billing error",
        "network_category": "PROCESSING_ERROR",
        "reg_z_basis": "BILLING_ERROR",
    },
]
DISPUTE_REASON_CODES = [row["reason_code"] for row in DISPUTE_REASON_CATALOG]

POLICY_NOTES = [
    "While a dispute is pending resolution the issuer may not collect the disputed "
    "amount, report it adversely, or close the account because of the dispute; those "
    "records live in CardBook, so CardGuard states this policy and does not enforce "
    "it as data.",
    "A dispute opened on an ACTIVE card is allowed; card_status_at_open records that "
    "the charge was disputed before the card was frozen.",
    "BLOCKED is terminal in this desk; the recovery from a wrong block is a "
    "replacement card outside this system.",
]

OPENING_INSTANT = "2026-07-20T14:00:00+00:00"


# --------------------------------------------------------------------------
# State models
# --------------------------------------------------------------------------


class CardProtectionRecord(BaseModel):
    """CardGuard's mirror of a household card plus the freeze state it owns."""

    card_reference: str = Field(description="Simulator-local card mirror identifier.")
    last4: str = Field(description="Last four digits only; no PAN is stored.")
    product_label: str = Field(description="Human label mirrored from CardBook.")
    currency: str = Field(default=CURRENCY, description="Fixed USD.")
    timezone: str = Field(default=TIMEZONE, description="Fixed America/Chicago.")
    cycle_close_day: int = Field(default=CYCLE_CLOSE_DAY, description="Statement cycle close day.")
    status: Literal["ACTIVE", "FROZEN", "BLOCKED"] = Field(description="Current card status.")
    status_since: str = Field(description="When the current status became effective.")
    current_status_change_reference: Optional[str] = Field(
        default=None, description="Latest accepted CardStatusChange, or null when seeded ACTIVE."
    )
    open_dispute_count: int = Field(default=0, ge=0, description="Live dispute count.")
    dispute_count: int = Field(default=0, ge=0, description="Total disputes ever opened.")


class StatusCorrection(BaseModel):
    """Repair note attached to a CardStatusChange."""

    reason_code: Optional[str] = Field(default=None, description="Replacement reason code applied.")
    note: str = Field(description="Why the change was corrected.")
    corrected_at: str = Field(description="When the correction was recorded.")


class CardStatusChange(BaseModel):
    """Append-only evidence for one card status transition."""

    status_change_reference: str = Field(description="Opaque reference for this change.")
    card_reference: str = Field(description="The household card whose status changed.")
    from_status: Literal["ACTIVE", "FROZEN"] = Field(description="Status before the change.")
    to_status: Literal["ACTIVE", "FROZEN", "BLOCKED"] = Field(description="Status after the change.")
    reason_code: str = Field(description="Reason code from the catalog for this transition.")
    reason_note: str = Field(description="Treasurer's explanation.")
    effective_at: str = Field(description="When the change takes effect.")
    recorded_at: str = Field(description="When the record was written.")
    recorded_by: str = Field(default="treasurer", description="Always treasurer.")
    linked_dispute_reference: Optional[str] = Field(
        default=None, description="Dispute this freeze was taken because of."
    )
    reverses_status_change_reference: Optional[str] = Field(
        default=None, description="Freeze this unfreeze reverses."
    )
    correction: Optional[StatusCorrection] = Field(
        default=None, description="Correction record, when the latest change was repaired."
    )


class DisputedTransactionSnapshot(BaseModel):
    """Immutable record of the CardBook facts received at dispute open."""

    transaction_reference: str = Field(description="CardBook transaction key.")
    card_reference: str = Field(description="Card the transaction belongs to.")
    last4: str = Field(description="Last four digits of the card.")
    merchant_name: str = Field(description="Merchant name exactly as CardBook supplied it.")
    merchant_category_code: Optional[str] = Field(default=None, description="Optional four-digit MCC.")
    amount: float = Field(description="Full posted amount in decimal USD.")
    currency: str = Field(default=CURRENCY, description="USD.")
    transaction_date: str = Field(description="ISO date of the charge.")
    posting_date: Optional[str] = Field(default=None, description="Optional ISO posting date.")
    billing_state: Literal["UNBILLED", "STATEMENT"] = Field(description="Whether the item is billed.")
    statement_reference: Optional[str] = Field(default=None, description="CardBook statement key.")
    statement_date: Optional[str] = Field(default=None, description="ISO statement close date.")
    card_transaction_revision: Optional[int] = Field(default=None, description="CardBook revision.")
    captured_at: str = Field(description="When CardGuard snapshotted the facts.")


class DisputeEvidence(BaseModel):
    """Append-only supporting item, retired by withdrawal."""

    evidence_reference: str = Field(description="Opaque reference for the evidence item.")
    dispute_reference: str = Field(description="The dispute this evidence supports.")
    kind: Literal[
        "RECEIPT",
        "STATEMENT_COPY",
        "MERCHANT_CORRESPONDENCE",
        "CANCELLATION_POLICY",
        "RETURN_POLICY",
        "SHIPPING_TRACKING",
        "WRITTEN_EXPLANATION",
        "OTHER",
    ] = Field(description="Evidence kind.")
    description: str = Field(description="What the item shows.")
    document_reference: Optional[str] = Field(default=None, description="Opaque stored-document key.")
    supplied_at: str = Field(description="When the item was recorded.")
    withdrawn_at: Optional[str] = Field(default=None, description="When the item was retired.")
    withdraw_reason: Optional[str] = Field(default=None, description="Why the item was retired.")


class OutcomeEntry(BaseModel):
    """One recorded network outcome; superseded entries stay readable."""

    outcome_reference: str = Field(description="Opaque reference for this outcome entry.")
    outcome: Literal["WON", "LOST"] = Field(description="Decision.")
    decided_at: str = Field(description="When the decision was recorded.")
    amount_recovered: float = Field(description="Decimal USD recovered.")
    network_case_reference: Optional[str] = Field(default=None, description="Issuer case key.")
    credit_transaction_reference: Optional[str] = Field(default=None, description="CardBook credit key.")
    note: Optional[str] = Field(default=None, description="Decision note.")
    superseded: bool = Field(default=False, description="True once replaced by a correction.")
    correction_reason: Optional[str] = Field(default=None, description="Why the outcome was replaced.")


class DisputeRevision(BaseModel):
    """One correct_dispute revision with the values it replaced."""

    revision: int = Field(description="Revision number this entry produced.")
    corrected_at: str = Field(description="When the correction was recorded.")
    reason_code_for_change: str = Field(description="Why the correction was made.")
    note: str = Field(description="Detail of the correction.")
    prior_values: Dict[str, str] = Field(default_factory=dict, description="Values replaced, as text.")
    prior_transaction: DisputedTransactionSnapshot = Field(description="Snapshot before the revision.")


class Dispute(BaseModel):
    """CardGuard's owned dispute record for one CardBook transaction."""

    dispute_reference: str = Field(description="Opaque reference recorded against the CardBook line.")
    card_reference: str = Field(description="Card the disputed transaction belongs to.")
    transaction: DisputedTransactionSnapshot = Field(description="Current snapshot of the facts.")
    prior_transactions: List[DisputedTransactionSnapshot] = Field(
        default_factory=list, description="Earlier snapshots retained across corrections."
    )
    reason_code: Literal[
        "NOT_RECOGNIZED",
        "DUPLICATE_CHARGE",
        "INCORRECT_AMOUNT",
        "GOODS_NOT_RECEIVED",
        "GOODS_NOT_AS_DESCRIBED",
        "CANCELLED_SUBSCRIPTION",
        "CREDIT_NOT_PROCESSED",
        "OTHER",
    ] = Field(description="Dispute reason code.")
    description: str = Field(description="Treasurer's account of the billing error.")
    disputed_amount: float = Field(description="Decimal USD under dispute.")
    currency: str = Field(default=CURRENCY, description="USD.")
    status: Literal["UNSUBMITTED", "SUBMITTED", "WON", "LOST", "CLOSED"] = Field(description="Dispute status.")
    opened_at: str = Field(description="When the dispute was opened.")
    submitted_at: Optional[str] = Field(default=None, description="When the dispute was submitted.")
    notice_deadline: Optional[str] = Field(default=None, description="statement_date + 60 days, or null.")
    acknowledgement_due_at: Optional[str] = Field(default=None, description="submitted_at + 30 days.")
    resolution_due_at: Optional[str] = Field(default=None, description="Earlier of two cycle closes and +90 days.")
    resolution_late: bool = Field(default=False, description="Decision recorded after resolution_due_at.")
    network_case_reference: Optional[str] = Field(default=None, description="Issuer or network case key.")
    outcome: Optional[Literal["WON", "LOST"]] = Field(default=None, description="Recorded decision.")
    decided_at: Optional[str] = Field(default=None, description="When the decision was recorded.")
    amount_recovered: float = Field(default=0.0, description="Decimal USD recovered.")
    credit_transaction_reference: Optional[str] = Field(default=None, description="CardBook credit key.")
    closed_at: Optional[str] = Field(default=None, description="When the dispute was closed.")
    close_reason_code: Optional[str] = Field(default=None, description="Closure reason code.")
    close_note: Optional[str] = Field(default=None, description="Closure explanation.")
    card_status_at_open: Literal["ACTIVE", "FROZEN", "BLOCKED"] = Field(description="Card status at open.")
    revision: int = Field(default=1, description="Starts at 1 and increments per correction.")
    evidence: List[DisputeEvidence] = Field(default_factory=list, description="Evidence items, withdrawn included.")
    outcome_history: List[OutcomeEntry] = Field(default_factory=list, description="Every recorded outcome.")
    revisions: List[DisputeRevision] = Field(default_factory=list, description="Every correction revision.")


class DisputeEvent(BaseModel):
    """Append-only audit row."""

    event_id: str = Field(description="Opaque monotonic event identifier.")
    occurred_at: str = Field(description="When the event was written.")
    event_type: Literal[
        "CARD_FROZEN",
        "CARD_UNFROZEN",
        "CARD_BLOCKED",
        "STATUS_CHANGE_CORRECTED",
        "DISPUTE_OPENED",
        "DISPUTE_CORRECTED",
        "EVIDENCE_ADDED",
        "EVIDENCE_WITHDRAWN",
        "DISPUTE_SUBMITTED",
        "OUTCOME_RECORDED",
        "OUTCOME_SUPERSEDED",
        "DISPUTE_CLOSED",
    ] = Field(description="Event type.")
    dispute_reference: Optional[str] = Field(default=None, description="Related dispute.")
    card_reference: str = Field(description="Related household card.")
    transaction_reference: Optional[str] = Field(default=None, description="Related CardBook transaction.")
    note: str = Field(description="Short human-readable summary.")
    references: Dict[str, str] = Field(default_factory=dict, description="Opaque keys produced by the event.")


class MainModel(BaseModel):
    """Complete CardGuard state."""

    current_time: str = Field(default=OPENING_INSTANT, description="Desk clock, ISO 8601 instant.")
    cards: Dict[str, CardProtectionRecord] = Field(default_factory=dict, description="Cards by reference.")
    status_changes: Dict[str, CardStatusChange] = Field(default_factory=dict, description="Status changes by ref.")
    disputes: Dict[str, Dispute] = Field(default_factory=dict, description="Disputes by reference.")
    evidence: Dict[str, DisputeEvidence] = Field(default_factory=dict, description="Evidence items by ref.")
    events: List[DisputeEvent] = Field(default_factory=list, description="Audit trail, oldest first.")
    status_change_seq: int = Field(default=0, description="Card status change counter.")
    dispute_seq: int = Field(default=0, description="Dispute counter.")
    evidence_seq: int = Field(default=0, description="Evidence counter.")
    outcome_seq: int = Field(default=0, description="Outcome entry counter.")
    event_seq: int = Field(default=0, description="Event counter.")


DATABASE_SCHEMA = [
    CardProtectionRecord,
    StatusCorrection,
    CardStatusChange,
    DisputedTransactionSnapshot,
    DisputeEvidence,
    OutcomeEntry,
    DisputeRevision,
    Dispute,
    DisputeEvent,
    MainModel,
]


AUTHORING_POLICY = {
    "seed": [
        "/current_time",
        "/cards",
        "/status_changes",
        "/disputes",
        "/evidence",
        "/events",
    ],
    "advance": [],
    "protected": [
        "/cards/*/card_reference",
        "/cards/*/last4",
        "/status_changes/*/card_reference",
        "/disputes/*/dispute_reference",
        "/disputes/*/card_reference",
        "/evidence/*/dispute_reference",
    ],
    "collections": {
        "/cards": {"key": "card_reference"},
        "/status_changes": {"key": "status_change_reference", "counter": "/status_change_seq"},
        "/disputes": {"key": "dispute_reference", "counter": "/dispute_seq"},
        "/evidence": {"key": "evidence_reference", "counter": "/evidence_seq"},
    },
}


def _opening_cards() -> Dict[str, CardProtectionRecord]:
    return {
        "CARD-4412": CardProtectionRecord(
            card_reference="CARD-4412",
            last4="4412",
            product_label="Household rewards card",
            status="ACTIVE",
            status_since=OPENING_INSTANT,
        ),
        "CARD-9087": CardProtectionRecord(
            card_reference="CARD-9087",
            last4="9087",
            product_label="Household everyday card",
            status="ACTIVE",
            status_since=OPENING_INSTANT,
        ),
    }


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Domain invariants the host cannot infer from path permissions."""

    cards = after.get("cards") or {}
    disputes = after.get("disputes") or {}
    changes = after.get("status_changes") or {}
    evidence = after.get("evidence") or {}

    for ref, card in cards.items():
        if card.get("card_reference") != ref:
            raise ValueError(
                f"card {ref}: field card_reference is {card.get('card_reference')!r}; "
                f"the map key must equal the record's card_reference ({ref!r})"
            )
        if card.get("status") not in CARD_STATUSES:
            raise ValueError(
                f"card {ref}: field status is {card.get('status')!r}; accepted values are "
                f"{CARD_STATUSES}"
            )
        if card.get("last4") not in ("4412", "9087"):
            raise ValueError(
                f"card {ref}: field last4 is {card.get('last4')!r}; accepted values are '4412' or '9087'"
            )

    for ref, change in changes.items():
        if change.get("status_change_reference") != ref:
            raise ValueError(
                f"status change {ref}: field status_change_reference is "
                f"{change.get('status_change_reference')!r}; the map key must equal it"
            )
        if change.get("card_reference") not in cards:
            raise ValueError(
                f"status change {ref}: field card_reference is {change.get('card_reference')!r}; "
                f"accepted values are existing card references {sorted(cards)}"
            )
        if change.get("from_status") == "BLOCKED":
            raise ValueError(
                f"status change {ref}: field from_status is 'BLOCKED'; BLOCKED has no exit so "
                f"accepted from_status values are 'ACTIVE' or 'FROZEN'"
            )

    for ref, dispute in disputes.items():
        if dispute.get("dispute_reference") != ref:
            raise ValueError(
                f"dispute {ref}: field dispute_reference is {dispute.get('dispute_reference')!r}; "
                f"the map key must equal it"
            )
        if dispute.get("card_reference") not in cards:
            raise ValueError(
                f"dispute {ref}: field card_reference is {dispute.get('card_reference')!r}; "
                f"accepted values are existing card references {sorted(cards)}"
            )
        tx = dispute.get("transaction") or {}
        if tx.get("card_reference") != dispute.get("card_reference"):
            raise ValueError(
                f"dispute {ref}: field transaction.card_reference is {tx.get('card_reference')!r} but "
                f"card_reference is {dispute.get('card_reference')!r}; the snapshot card must match"
            )
        live = dispute.get("status") in LIVE_DISPUTE_STATUSES
        if live:
            others = [
                other
                for other_ref, other in disputes.items()
                if other_ref != ref
                and other.get("transaction", {}).get("transaction_reference")
                == tx.get("transaction_reference")
                and other.get("status") in LIVE_DISPUTE_STATUSES
            ]
            if others:
                raise ValueError(
                    f"dispute {ref}: field status is {dispute.get('status')!r} on transaction "
                    f"{tx.get('transaction_reference')!r}; at most one live dispute per transaction, "
                    f"already live: {sorted(others)}"
                )

    for ref, item in evidence.items():
        if item.get("evidence_reference") != ref:
            raise ValueError(
                f"evidence {ref}: field evidence_reference is {item.get('evidence_reference')!r}; "
                f"the map key must equal it"
            )
        if item.get("dispute_reference") not in disputes:
            raise ValueError(
                f"evidence {ref}: field dispute_reference is {item.get('dispute_reference')!r}; "
                f"accepted values are existing dispute references {sorted(disputes)}"
            )


# --------------------------------------------------------------------------
# Helpers
# --------------------------------------------------------------------------


def _parse_instant(value: str) -> datetime:
    text = value.strip()
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    parsed = datetime.fromisoformat(text)
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed


def _local_date(instant: datetime) -> date:
    return (instant.astimezone(timezone(LOCAL_OFFSET))).date()


def _parse_date(value: str) -> date:
    text = value.strip()
    parsed = date.fromisoformat(text)
    if parsed.isoformat() != text:
        raise ValueError(f"date {value!r} must be written as YYYY-MM-DD")
    return parsed


def _refusal(code: str, message: str, field: Optional[str] = None) -> dict:
    error = {"code": code, "message": message}
    if field is not None:
        error["field"] = field
    return {"error": error}


MAX_AMOUNT = Decimal("1000000000.00")


def _amount_decimal(value) -> Optional[Decimal]:
    """Return a supported finite Decimal for a JSON number, or None when it is unusable."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    try:
        if not math.isfinite(float(value)):
            return None
        number = Decimal(str(value))
    except (InvalidOperation, OverflowError, ValueError):
        return None
    if not number.is_finite() or abs(number) > MAX_AMOUNT:
        return None
    return number


def _money(value: float) -> float:
    """Round a USD amount to whole cents with decimal arithmetic, never binary float drift."""
    number = _amount_decimal(value)
    if number is None:
        raise ValueError(f"amount {value!r} is not a supported finite USD amount")
    return float(number.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))


def _cycle_close_after(start: datetime, closes: int) -> date:
    """Return the date of the nth cycle close on the 18th strictly after start's local date."""
    local = _local_date(start)
    year, month = local.year, local.month
    found = 0
    while True:
        candidate = date(year, month, CYCLE_CLOSE_DAY)
        if candidate > local:
            found += 1
            if found == closes:
                return candidate
        month += 1
        if month > 12:
            month = 1
            year += 1


def _resolution_due(submitted: datetime) -> datetime:
    closes = _cycle_close_after(submitted, RESOLUTION_BILLING_CYCLES)
    cycle_instant = datetime(
        closes.year, closes.month, closes.day, 0, 0, 0, tzinfo=timezone(LOCAL_OFFSET)
    ).astimezone(timezone.utc)
    cap = submitted + timedelta(days=RESOLUTION_MAX_DAYS)
    return min(cycle_instant, cap)


def _iso(instant: datetime) -> str:
    return instant.astimezone(timezone.utc).isoformat()


# --------------------------------------------------------------------------
# Environment
# --------------------------------------------------------------------------


class CardGuard:
    """Card-protection desk for the two Maplewood household cards."""

    def __init__(self, config: dict):
        self.config = MainModel(**config)
        if not self.config.cards:
            self.config.cards = _opening_cards()

    # -- internal helpers ---------------------------------------------------

    def _now(self) -> datetime:
        return _parse_instant(self.config.current_time)

    def _local_today(self) -> date:
        return _local_date(self._now())

    def _next_seq(self, field: str) -> int:
        value = getattr(self.config, field) + 1
        setattr(self.config, field, value)
        return value

    def _card(self, card_reference: str) -> Optional[CardProtectionRecord]:
        return self.config.cards.get(card_reference)

    def _dispute(self, dispute_reference: str) -> Optional[Dispute]:
        return self.config.disputes.get(dispute_reference)

    def _card_of_dispute(self, dispute: Dispute) -> Optional[CardProtectionRecord]:
        return self.config.cards.get(dispute.card_reference)

    def _recount(self, card_reference: str) -> None:
        card = self.config.cards.get(card_reference)
        if card is None:
            return
        rows = [d for d in self.config.disputes.values() if d.card_reference == card_reference]
        card.dispute_count = len(rows)
        card.open_dispute_count = len([d for d in rows if d.status in LIVE_DISPUTE_STATUSES])

    def _deadline_state(self, dispute: Dispute) -> str:
        if dispute.status in ("WON", "LOST", "CLOSED"):
            return "TERMINAL"
        now = self._now()
        today = self._local_today()
        if dispute.status == "UNSUBMITTED":
            if dispute.notice_deadline is not None:
                if today > _parse_date(dispute.notice_deadline):
                    return "NOTICE_DEADLINE_PASSED"
            return "NOTICE_WINDOW_OPEN"
        if dispute.resolution_due_at is not None:
            if now > _parse_instant(dispute.resolution_due_at):
                return "RESOLUTION_OVERDUE"
        return "WITHIN_RESOLUTION_WINDOW"

    def _live_evidence(self, dispute: Dispute) -> List[DisputeEvidence]:
        return [e for e in dispute.evidence if e.withdrawn_at is None]

    def _event(
        self,
        event_type: str,
        card_reference: str,
        note: str,
        dispute_reference: Optional[str] = None,
        transaction_reference: Optional[str] = None,
        references: Optional[Dict[str, str]] = None,
    ) -> DisputeEvent:
        seq = self._next_seq("event_seq")
        event = DisputeEvent(
            event_id=f"EVT-{seq:06d}",
            occurred_at=self.config.current_time,
            event_type=event_type,
            dispute_reference=dispute_reference,
            card_reference=card_reference,
            transaction_reference=transaction_reference,
            note=note,
            references=references or {},
        )
        self.config.events.append(event)
        return event

    def _status_change_payload(self, change: CardStatusChange) -> dict:
        return {
            "status_change_reference": change.status_change_reference,
            "card_reference": change.card_reference,
            "from_status": change.from_status,
            "to_status": change.to_status,
            "reason_code": change.reason_code,
            "reason_note": change.reason_note,
            "effective_at": change.effective_at,
            "recorded_at": change.recorded_at,
            "recorded_by": change.recorded_by,
            "linked_dispute_reference": change.linked_dispute_reference,
            "reverses_status_change_reference": change.reverses_status_change_reference,
            "correction": (
                None
                if change.correction is None
                else {
                    "reason_code": change.correction.reason_code,
                    "note": change.correction.note,
                    "corrected_at": change.correction.corrected_at,
                }
            ),
        }

    def _card_payload(self, card: CardProtectionRecord) -> dict:
        return {
            "card_reference": card.card_reference,
            "last4": card.last4,
            "product_label": card.product_label,
            "currency": card.currency,
            "timezone": card.timezone,
            "cycle_close_day": card.cycle_close_day,
            "status": card.status,
            "status_since": card.status_since,
            "current_status_change_reference": card.current_status_change_reference,
            "open_dispute_count": card.open_dispute_count,
            "dispute_count": card.dispute_count,
        }

    def _snapshot_payload(self, snap: DisputedTransactionSnapshot) -> dict:
        return {
            "transaction_reference": snap.transaction_reference,
            "card_reference": snap.card_reference,
            "last4": snap.last4,
            "merchant_name": snap.merchant_name,
            "merchant_category_code": snap.merchant_category_code,
            "amount": _money(snap.amount),
            "currency": snap.currency,
            "transaction_date": snap.transaction_date,
            "posting_date": snap.posting_date,
            "billing_state": snap.billing_state,
            "statement_reference": snap.statement_reference,
            "statement_date": snap.statement_date,
            "card_transaction_revision": snap.card_transaction_revision,
            "captured_at": snap.captured_at,
        }

    def _evidence_payload(self, item: DisputeEvidence) -> dict:
        return {
            "evidence_reference": item.evidence_reference,
            "dispute_reference": item.dispute_reference,
            "kind": item.kind,
            "description": item.description,
            "document_reference": item.document_reference,
            "supplied_at": item.supplied_at,
            "withdrawn_at": item.withdrawn_at,
            "withdraw_reason": item.withdraw_reason,
        }

    def _outcome_payload(self, entry: OutcomeEntry) -> dict:
        return {
            "outcome_reference": entry.outcome_reference,
            "outcome": entry.outcome,
            "decided_at": entry.decided_at,
            "amount_recovered": _money(entry.amount_recovered),
            "network_case_reference": entry.network_case_reference,
            "credit_transaction_reference": entry.credit_transaction_reference,
            "note": entry.note,
            "superseded": entry.superseded,
            "correction_reason": entry.correction_reason,
        }

    def _revision_payload(self, rev: DisputeRevision) -> dict:
        return {
            "revision": rev.revision,
            "corrected_at": rev.corrected_at,
            "reason_code_for_change": rev.reason_code_for_change,
            "note": rev.note,
            "prior_values": dict(rev.prior_values),
            "prior_transaction": self._snapshot_payload(rev.prior_transaction),
        }

    def _dispute_payload(self, dispute: Dispute) -> dict:
        card = self._card_of_dispute(dispute)
        return {
            "dispute_reference": dispute.dispute_reference,
            "card_reference": dispute.card_reference,
            "status": dispute.status,
            "reason_code": dispute.reason_code,
            "description": dispute.description,
            "disputed_amount": _money(dispute.disputed_amount),
            "currency": dispute.currency,
            "opened_at": dispute.opened_at,
            "submitted_at": dispute.submitted_at,
            "notice_deadline": dispute.notice_deadline,
            "acknowledgement_due_at": dispute.acknowledgement_due_at,
            "resolution_due_at": dispute.resolution_due_at,
            "resolution_late": dispute.resolution_late,
            "network_case_reference": dispute.network_case_reference,
            "outcome": dispute.outcome,
            "decided_at": dispute.decided_at,
            "amount_recovered": _money(dispute.amount_recovered),
            "credit_transaction_reference": dispute.credit_transaction_reference,
            "closed_at": dispute.closed_at,
            "close_reason_code": dispute.close_reason_code,
            "close_note": dispute.close_note,
            "card_status_at_open": dispute.card_status_at_open,
            "card_status_now": card.status if card is not None else None,
            "revision": dispute.revision,
            "deadline_state": self._deadline_state(dispute),
            "live_evidence_count": len(self._live_evidence(dispute)),
            "transaction": self._snapshot_payload(dispute.transaction),
            "evidence": [self._evidence_payload(e) for e in dispute.evidence],
            "outcome_history": [self._outcome_payload(o) for o in dispute.outcome_history],
            "revisions": [self._revision_payload(r) for r in dispute.revisions],
        }

    def _dispute_summary(self, dispute: Dispute) -> dict:
        return {
            "dispute_reference": dispute.dispute_reference,
            "card_reference": dispute.card_reference,
            "transaction_reference": dispute.transaction.transaction_reference,
            "merchant_name": dispute.transaction.merchant_name,
            "reason_code": dispute.reason_code,
            "disputed_amount": _money(dispute.disputed_amount),
            "status": dispute.status,
            "opened_at": dispute.opened_at,
            "notice_deadline": dispute.notice_deadline,
            "deadline_state": self._deadline_state(dispute),
        }

    # -- discovery reads ----------------------------------------------------

    @tool
    def get_reference_data(self) -> dict:
        """Return the two mirrored household cards plus every closed catalog and clock constant.

        Use this first: it resolves a last4 seen in CardBook (4412 or 9087) to the
        card_reference this desk cites, and lists the reason codes each write tool accepts.

        Returns:
            dict: cards (both card protection records), catalogs (card statuses, freeze,
            unfreeze, block and close reason codes, evidence kinds, dispute reasons with
            network_category and reg_z_basis), constants (currency, timezone, cycle close
            day, 60/30/90-day windows) and policy_notes.
        """
        cards = sorted(self.config.cards.values(), key=lambda c: c.last4)
        return {
            "cards": [self._card_payload(c) for c in cards],
            "catalogs": {
                "card_statuses": list(CARD_STATUSES),
                "freeze_reason_codes": list(FREEZE_REASON_CODES),
                "unfreeze_reason_codes": list(UNFREEZE_REASON_CODES),
                "block_reason_codes": list(BLOCK_REASON_CODES),
                "close_reason_codes": list(CLOSE_REASON_CODES),
                "evidence_kinds": list(EVIDENCE_KINDS),
                "dispute_statuses": list(DISPUTE_STATUSES),
                "deadline_states": list(DEADLINE_STATES),
                "dispute_reason_codes": [dict(row) for row in DISPUTE_REASON_CATALOG],
            },
            "constants": {
                "currency": CURRENCY,
                "timezone": TIMEZONE,
                "cycle_close_day": CYCLE_CLOSE_DAY,
                "notice_window_days": NOTICE_WINDOW_DAYS,
                "acknowledgement_days": ACKNOWLEDGEMENT_DAYS,
                "resolution_max_days": RESOLUTION_MAX_DAYS,
                "resolution_billing_cycles": RESOLUTION_BILLING_CYCLES,
            },
            "policy_notes": list(POLICY_NOTES),
            "current_time": self.config.current_time,
        }

    @tool
    def list_cards(
        self,
        card_reference: Optional[str] = None,
        last4: Optional[str] = None,
        status: Optional[Literal["ACTIVE", "FROZEN", "BLOCKED"]] = None,
        limit: int = 25,
        offset: int = 0,
    ) -> dict:
        """List household card protection records, optionally filtered by card, last4 or status.

        Args:
            card_reference: Exact card reference filter, e.g. CARD-4412.
            last4: Filter by last four digits, 4412 or 9087.
            status: ACTIVE, FROZEN, or BLOCKED.
            limit: Maximum rows returned, 1-50; defaults to 25.
            offset: Rows to skip for pagination; defaults to 0.

        Returns:
            dict: items (card_reference, last4, product_label, status, status_since,
            current_status_change_reference, open_dispute_count, dispute_count), total,
            limit and offset; an unmatched filter yields an empty items list.
        """
        if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= 50:
            return _refusal("invalid_limit", "limit must be an integer from 1 to 50.", "limit")
        if isinstance(offset, bool) or not isinstance(offset, int) or offset < 0:
            return _refusal("invalid_offset", "offset must be an integer of 0 or more.", "offset")
        if status is not None and status not in CARD_STATUSES:
            return _refusal(
                "invalid_status",
                "status must be one of ACTIVE, FROZEN, BLOCKED.",
                "status",
            )
        rows = sorted(self.config.cards.values(), key=lambda c: c.last4)
        if card_reference is not None:
            rows = [c for c in rows if c.card_reference == card_reference]
        if last4 is not None:
            rows = [c for c in rows if c.last4 == last4]
        if status is not None:
            rows = [c for c in rows if c.status == status]
        total = len(rows)
        page = rows[offset : offset + limit]
        return {
            "items": [self._card_payload(c) for c in page],
            "total": total,
            "limit": limit,
            "offset": offset,
        }

    @tool
    def get_card_protection(self, card_reference: str) -> dict:
        """Read one card's protection record, its whole status-change history and its disputes.

        Args:
            card_reference: The card to read, e.g. CARD-4412, from get_reference_data or
                list_cards.

        Returns:
            dict: card (current status and counts), status_changes (newest first, including
            corrections) and disputes (a summary row per dispute with status and
            notice_deadline).
        """
        if not isinstance(card_reference, str) or not card_reference.strip():
            return _refusal(
                "invalid_request", "card_reference is required.", "card_reference"
            )
        card = self._card(card_reference)
        if card is None:
            return _refusal(
                "card_not_found",
                "No household card matches that card_reference.",
                "card_reference",
            )
        changes = [
            c for c in self.config.status_changes.values() if c.card_reference == card_reference
        ]
        changes.sort(key=lambda c: c.status_change_reference, reverse=True)
        disputes = [d for d in self.config.disputes.values() if d.card_reference == card_reference]
        disputes.sort(key=lambda d: (d.opened_at, d.dispute_reference), reverse=True)
        return {
            "card": self._card_payload(card),
            "status_changes": [self._status_change_payload(c) for c in changes],
            "disputes": [self._dispute_summary(d) for d in disputes],
        }

    @tool
    def get_transaction_dispute_standing(self, transaction_reference: str) -> dict:
        """Read dispute standing for one CardBook transaction reference.

        Args:
            transaction_reference: The CardBook transaction reference to check, e.g.
                TXN-2026-0717-HARBORVIEW.

        Returns:
            dict: active_dispute_reference (the live UNSUBMITTED or SUBMITTED dispute, else
            null) with its status, reason, disputed_amount, notice_deadline and
            deadline_state, plus last_dispute_reference, card_reference, card_status,
            card_status_at_open and dispute_count; a transaction with no dispute is a
            normal result, not a refusal.
        """
        if not isinstance(transaction_reference, str) or not transaction_reference.strip():
            return _refusal(
                "invalid_request",
                "transaction_reference is required.",
                "transaction_reference",
            )
        rows = [
            d
            for d in self.config.disputes.values()
            if d.transaction.transaction_reference == transaction_reference
        ]
        rows.sort(key=lambda d: (d.opened_at, d.dispute_reference))
        live = [d for d in rows if d.status in LIVE_DISPUTE_STATUSES]
        active = live[-1] if live else None
        last = rows[-1] if rows else None
        card_reference = (active or last).card_reference if (active or last) else None
        card = self.config.cards.get(card_reference) if card_reference else None
        return {
            "transaction_reference": transaction_reference,
            "active_dispute_reference": active.dispute_reference if active else None,
            "status": (active or last).status if (active or last) else None,
            "reason_code": (active or last).reason_code if (active or last) else None,
            "disputed_amount": _money((active or last).disputed_amount) if (active or last) else None,
            "notice_deadline": (active or last).notice_deadline if (active or last) else None,
            "deadline_state": self._deadline_state(active or last) if (active or last) else None,
            "last_dispute_reference": last.dispute_reference if last else None,
            "last_status": last.status if last else None,
            "last_closed_reason_code": last.close_reason_code if last else None,
            "card_reference": card_reference,
            "card_status": card.status if card is not None else None,
            "card_status_at_open": (active or last).card_status_at_open if (active or last) else None,
            "dispute_count": len(rows),
        }

    # -- card status writes -------------------------------------------------

    def _card_changes(self, card_reference: str) -> List[CardStatusChange]:
        rows = [
            c for c in self.config.status_changes.values() if c.card_reference == card_reference
        ]
        rows.sort(key=lambda c: c.status_change_reference)
        return rows

    def _check_effective(
        self, card: CardProtectionRecord, effective_at: Optional[str]
    ) -> dict:
        """Validate effective_at and return a ready-to-use payload or a refusal."""
        if effective_at is None:
            instant = self._now()
        else:
            if not isinstance(effective_at, str) or not effective_at.strip():
                return {"error": _refusal(
                    "invalid_effective_at",
                    "effective_at must be an ISO 8601 date-time string.",
                    "effective_at",
                )["error"]}
            try:
                instant = _parse_instant(effective_at)
            except ValueError:
                return {"error": _refusal(
                    "invalid_effective_at",
                    "effective_at must be an ISO 8601 date-time string.",
                    "effective_at",
                )["error"]}
        now = self._now()
        if instant > now:
            return {"error": _refusal(
                "future_effective_at",
                f"effective_at {_iso(instant)} is after current_time {self.config.current_time}; "
                "a card status change cannot take effect in the future.",
                "effective_at",
            )["error"]}
        changes = self._card_changes(card.card_reference)
        floor_text = changes[-1].effective_at if changes else card.status_since
        floor = _parse_instant(floor_text)
        if instant < floor:
            return {"error": _refusal(
                "effective_at_before_predecessor",
                f"effective_at {_iso(instant)} precedes the card's current status change at "
                f"{floor_text}; supply an instant on or after it.",
                "effective_at",
            )["error"]}
        return {"effective_at": _iso(instant)}

    def _new_status_change(
        self,
        card: CardProtectionRecord,
        to_status: str,
        reason_code: str,
        reason_note: str,
        effective_at: str,
        linked_dispute_reference: Optional[str] = None,
        reverses_status_change_reference: Optional[str] = None,
    ) -> CardStatusChange:
        seq = self._next_seq("status_change_seq")
        reference = f"CHG-{seq:06d}"
        while reference in self.config.status_changes:
            seq = self._next_seq("status_change_seq")
            reference = f"CHG-{seq:06d}"
        change = CardStatusChange(
            status_change_reference=reference,
            card_reference=card.card_reference,
            from_status=card.status,
            to_status=to_status,
            reason_code=reason_code,
            reason_note=reason_note,
            effective_at=effective_at,
            recorded_at=self.config.current_time,
            linked_dispute_reference=linked_dispute_reference,
            reverses_status_change_reference=reverses_status_change_reference,
        )
        self.config.status_changes[reference] = change
        card.status = to_status
        card.status_since = effective_at
        card.current_status_change_reference = reference
        return change

    @tool
    def freeze_card(
        self,
        card_reference: str,
        reason_code: Literal[
            "SUSPECTED_FRAUD",
            "CARD_NOT_RECOGNIZED_CHARGE",
            "CARD_MISPLACED",
            "TRAVEL_LOCK",
            "HOUSEHOLD_REQUEST",
            "OTHER",
        ],
        reason_note: str,
        effective_at: Optional[str] = None,
        linked_dispute_reference: Optional[str] = None,
    ) -> dict:
        """Freeze an ACTIVE household card so new charges stop while the treasurer investigates.

        Args:
            card_reference: The card to freeze, from get_reference_data or list_cards.
            reason_code: SUSPECTED_FRAUD, CARD_NOT_RECOGNIZED_CHARGE, CARD_MISPLACED,
                TRAVEL_LOCK, HOUSEHOLD_REQUEST, or OTHER.
            reason_note: The treasurer's explanation; required and non-blank.
            effective_at: ISO 8601 date-time the freeze takes effect; defaults to current_time
                and may not be in the future or before the card's latest status change.
            linked_dispute_reference: Optional live dispute on this card that prompted the
                freeze.

        Returns:
            dict: card (new status, status_since, current_status_change_reference, dispute
            counts) and status_change (the appended CHG reference, from_status, to_status,
            reason_code, effective_at); read it back with get_card_protection.
        """
        if not isinstance(card_reference, str) or not card_reference.strip():
            return _refusal("invalid_request", "card_reference is required.", "card_reference")
        card = self._card(card_reference)
        if card is None:
            return _refusal(
                "card_not_found",
                "No household card matches that card_reference.",
                "card_reference",
            )
        if reason_code not in FREEZE_REASON_CODES:
            return _refusal(
                "invalid_reason_code",
                f"reason_code must be one of {', '.join(FREEZE_REASON_CODES)}.",
                "reason_code",
            )
        if not isinstance(reason_note, str) or not reason_note.strip():
            return _refusal(
                "invalid_reason_note",
                "reason_note is required and may not be blank.",
                "reason_note",
            )
        if card.status == "FROZEN":
            return _refusal(
                "invalid_card_status",
                f"Card {card.card_reference} is already FROZEN; a card can only be frozen from ACTIVE.",
                "card_reference",
            )
        if card.status == "BLOCKED":
            return _refusal(
                "invalid_card_status",
                f"Card {card.card_reference} is BLOCKED and cannot be frozen.",
                "card_reference",
            )
        linked = None
        if linked_dispute_reference is not None:
            dispute = self._dispute(linked_dispute_reference)
            if dispute is None:
                return _refusal(
                    "dispute_not_found",
                    "No dispute matches that linked_dispute_reference.",
                    "linked_dispute_reference",
                )
            if dispute.card_reference != card.card_reference:
                return _refusal(
                    "linked_dispute_card_mismatch",
                    f"Dispute {dispute.dispute_reference} belongs to card {dispute.card_reference}, "
                    f"not {card.card_reference}.",
                    "linked_dispute_reference",
                )
            if dispute.status not in LIVE_DISPUTE_STATUSES:
                return _refusal(
                    "linked_dispute_not_live",
                    f"Dispute {dispute.dispute_reference} is {dispute.status}; a linked dispute must "
                    "be UNSUBMITTED or SUBMITTED.",
                    "linked_dispute_reference",
                )
            linked = dispute.dispute_reference
        checked = self._check_effective(card, effective_at)
        if "error" in checked:
            return {"error": checked["error"]}
        change = self._new_status_change(
            card,
            "FROZEN",
            reason_code,
            reason_note,
            checked["effective_at"],
            linked_dispute_reference=linked,
        )
        self._event(
            "CARD_FROZEN",
            card.card_reference,
            f"Frozen: {reason_code}",
            dispute_reference=linked,
            references={
                "status_change_reference": change.status_change_reference,
                "from_status": change.from_status,
                "to_status": change.to_status,
            },
        )
        return {
            "card": self._card_payload(card),
            "status_change": self._status_change_payload(change),
        }

    @tool
    def unfreeze_card(
        self,
        card_reference: str,
        reason_code: Literal[
            "CHARGE_EXPLAINED",
            "CARD_FOUND",
            "FALSE_ALARM",
            "TRAVEL_COMPLETE",
            "MISTAKEN_CARD",
            "OTHER",
        ],
        reason_note: str,
        effective_at: Optional[str] = None,
        reverses_status_change_reference: Optional[str] = None,
    ) -> dict:
        """Return a FROZEN household card to ACTIVE once the treasurer's concern is cleared.

        Args:
            card_reference: The frozen card to return to ACTIVE.
            reason_code: CHARGE_EXPLAINED, CARD_FOUND, FALSE_ALARM, TRAVEL_COMPLETE,
                MISTAKEN_CARD, or OTHER.
            reason_note: The treasurer's explanation; required and non-blank.
            effective_at: ISO 8601 date-time the unfreeze takes effect; defaults to current_time
                and may not be in the future or before the latest status change.
            reverses_status_change_reference: Optional CHG reference of the freeze this unfreeze
                reverses; must be a freeze on the same card.

        Returns:
            dict: card (now ACTIVE with its status_since and current_status_change_reference) and
            status_change (the new CHG reference with reverses_status_change_reference).
            BLOCKED cards cannot be unfrozen; the recovery is a replacement card.
        """
        if not isinstance(card_reference, str) or not card_reference.strip():
            return _refusal("invalid_request", "card_reference is required.", "card_reference")
        card = self._card(card_reference)
        if card is None:
            return _refusal(
                "card_not_found",
                "No household card matches that card_reference.",
                "card_reference",
            )
        if reason_code not in UNFREEZE_REASON_CODES:
            return _refusal(
                "invalid_reason_code",
                f"reason_code must be one of {', '.join(UNFREEZE_REASON_CODES)}.",
                "reason_code",
            )
        if not isinstance(reason_note, str) or not reason_note.strip():
            return _refusal(
                "invalid_reason_note",
                "reason_note is required and may not be blank.",
                "reason_note",
            )
        if card.status == "ACTIVE":
            return _refusal(
                "invalid_card_status",
                f"Card {card.card_reference} is already ACTIVE; only a FROZEN card can be unfrozen.",
                "card_reference",
            )
        if card.status == "BLOCKED":
            return _refusal(
                "invalid_card_status",
                f"Card {card.card_reference} is BLOCKED and cannot be unfrozen.",
                "card_reference",
            )
        reverses = None
        if reverses_status_change_reference is not None:
            target = self.config.status_changes.get(reverses_status_change_reference)
            if target is None:
                return _refusal(
                    "status_change_not_found",
                    "No status change matches that reverses_status_change_reference.",
                    "reverses_status_change_reference",
                )
            if target.card_reference != card.card_reference:
                return _refusal(
                    "status_change_card_mismatch",
                    f"Status change {target.status_change_reference} belongs to card "
                    f"{target.card_reference}, not {card.card_reference}.",
                    "reverses_status_change_reference",
                )
            if target.to_status != "FROZEN":
                return _refusal(
                    "status_change_not_a_freeze",
                    f"Status change {target.status_change_reference} is "
                    f"{target.from_status} to {target.to_status}; only a freeze can be reversed.",
                    "reverses_status_change_reference",
                )
            reverses = target.status_change_reference
        checked = self._check_effective(card, effective_at)
        if "error" in checked:
            return {"error": checked["error"]}
        change = self._new_status_change(
            card,
            "ACTIVE",
            reason_code,
            reason_note,
            checked["effective_at"],
            reverses_status_change_reference=reverses,
        )
        self._event(
            "CARD_UNFROZEN",
            card.card_reference,
            f"Unfrozen: {reason_code}",
            references={
                "status_change_reference": change.status_change_reference,
                "from_status": change.from_status,
                "to_status": change.to_status,
            },
        )
        return {
            "card": self._card_payload(card),
            "status_change": self._status_change_payload(change),
        }

    @tool
    def block_card(
        self,
        card_reference: str,
        block_reason_code: Literal["LOST", "STOLEN", "FRAUD", "CARD_NOT_RECEIVED", "OTHER"],
        reason_note: str,
        effective_at: Optional[str] = None,
    ) -> dict:
        """Permanently block a lost, stolen, fraud-affected or never-received household card.

        Args:
            card_reference: The card to block terminally.
            block_reason_code: LOST, STOLEN, FRAUD, CARD_NOT_RECEIVED, or OTHER.
            reason_note: The treasurer's explanation; required and non-blank.
            effective_at: ISO 8601 date-time the block takes effect; defaults to current_time
                and may not be in the future or before the latest status change.

        Returns:
            dict: card (status BLOCKED) and status_change (the appended CHG reference). BLOCKED
            has no exit in this desk and blocking never cancels or decides an open dispute,
            which stays readable and submittable.
        """
        if not isinstance(card_reference, str) or not card_reference.strip():
            return _refusal("invalid_request", "card_reference is required.", "card_reference")
        card = self._card(card_reference)
        if card is None:
            return _refusal(
                "card_not_found",
                "No household card matches that card_reference.",
                "card_reference",
            )
        if block_reason_code not in BLOCK_REASON_CODES:
            return _refusal(
                "invalid_block_reason_code",
                f"block_reason_code must be one of {', '.join(BLOCK_REASON_CODES)}.",
                "block_reason_code",
            )
        if not isinstance(reason_note, str) or not reason_note.strip():
            return _refusal(
                "invalid_reason_note",
                "reason_note is required and may not be blank.",
                "reason_note",
            )
        if card.status == "BLOCKED":
            return _refusal(
                "invalid_card_status",
                f"Card {card.card_reference} is already BLOCKED.",
                "card_reference",
            )
        checked = self._check_effective(card, effective_at)
        if "error" in checked:
            return {"error": checked["error"]}
        change = self._new_status_change(
            card, "BLOCKED", block_reason_code, reason_note, checked["effective_at"]
        )
        self._event(
            "CARD_BLOCKED",
            card.card_reference,
            f"Blocked: {block_reason_code}",
            references={
                "status_change_reference": change.status_change_reference,
                "from_status": change.from_status,
                "to_status": change.to_status,
            },
        )
        return {
            "card": self._card_payload(card),
            "status_change": self._status_change_payload(change),
        }

    @tool
    def correct_card_status_change(
        self,
        status_change_reference: str,
        note: str,
        reason_code: Optional[str] = None,
        reason_note: Optional[str] = None,
        effective_at: Optional[str] = None,
    ) -> dict:
        """Repair a mis-keyed reason or effective time on a card's latest status change.

        The card's current status never changes here. A mistaken block is terminal by design
        and is not repairable; a mis-keyed card is fixed by unfreeze_card with MISTAKEN_CARD
        plus freeze_card on the right card.

        Args:
            status_change_reference: The status change to repair, from get_card_protection.
            note: Why the correction was made; required and non-blank.
            reason_code: Replacement reason code valid for the change's own transition.
            reason_note: Replacement explanation text.
            effective_at: Replacement ISO 8601 date-time; not before the preceding change and
                not after current_time.

        Returns:
            dict: status_change (the corrected record with its correction object) and card
            (unchanged status, status_since and current_status_change_reference).
        """
        if not isinstance(status_change_reference, str) or not status_change_reference.strip():
            return _refusal(
                "invalid_request", "status_change_reference is required.", "status_change_reference"
            )
        change = self.config.status_changes.get(status_change_reference)
        if change is None:
            return _refusal(
                "status_change_not_found",
                "No status change matches that status_change_reference.",
                "status_change_reference",
            )
        if not isinstance(note, str) or not note.strip():
            return _refusal("invalid_note", "note is required and may not be blank.", "note")
        card = self._card(change.card_reference)
        if card is None:
            return _refusal(
                "card_not_found", "The status change's card no longer exists.", "status_change_reference"
            )
        changes = self._card_changes(card.card_reference)
        if not changes or changes[-1].status_change_reference != change.status_change_reference:
            return _refusal(
                "status_change_not_latest",
                "Only the card's latest status change can be corrected.",
                "status_change_reference",
            )
        if change.to_status == "BLOCKED":
            return _refusal(
                "status_change_not_correctable",
                "A block is terminal by design and its reason cannot be repaired; the recovery is a "
                "replacement card outside this desk.",
                "status_change_reference",
            )
        if reason_code is None and reason_note is None and effective_at is None:
            return _refusal(
                "no_change_supplied",
                "Supply at least one of reason_code, reason_note or effective_at.",
                "reason_code",
            )
        catalog = FREEZE_REASON_CODES if change.to_status == "FROZEN" else UNFREEZE_REASON_CODES
        if reason_code is not None and reason_code not in catalog:
            return _refusal(
                "invalid_reason_code",
                f"reason_code for a {change.from_status} to {change.to_status} change must be one of "
                f"{', '.join(catalog)}.",
                "reason_code",
            )
        if reason_note is not None and (
            not isinstance(reason_note, str) or not reason_note.strip()
        ):
            return _refusal(
                "invalid_reason_note",
                "reason_note may not be blank when supplied.",
                "reason_note",
            )
        new_effective = change.effective_at
        if effective_at is not None:
            if not isinstance(effective_at, str) or not effective_at.strip():
                return _refusal(
                    "invalid_effective_at",
                    "effective_at must be an ISO 8601 date-time string.",
                    "effective_at",
                )
            try:
                instant = _parse_instant(effective_at)
            except ValueError:
                return _refusal(
                    "invalid_effective_at",
                    "effective_at must be an ISO 8601 date-time string.",
                    "effective_at",
                )
            if instant > self._now():
                return _refusal(
                    "future_effective_at",
                    f"effective_at {_iso(instant)} is after current_time "
                    f"{self.config.current_time}.",
                    "effective_at",
                )
            if len(changes) > 1:
                floor = _parse_instant(changes[-2].effective_at)
                if instant < floor:
                    return _refusal(
                        "effective_at_before_predecessor",
                        f"effective_at {_iso(instant)} precedes the card's previous status change "
                        f"at {changes[-2].effective_at}.",
                        "effective_at",
                    )
            else:
                floor = _parse_instant(card.status_since) if card.current_status_change_reference is None else None
                if floor is not None and instant < floor:
                    return _refusal(
                        "effective_at_before_predecessor",
                        f"effective_at {_iso(instant)} precedes the card's seeded status instant "
                        f"{card.status_since}.",
                        "effective_at",
                    )
            new_effective = _iso(instant)
        if reason_code is not None:
            change.reason_code = reason_code
        if reason_note is not None:
            change.reason_note = reason_note
        change.effective_at = new_effective
        change.correction = StatusCorrection(
            reason_code=reason_code,
            note=note,
            corrected_at=self.config.current_time,
        )
        if card.current_status_change_reference == change.status_change_reference:
            card.status_since = new_effective
        self._event(
            "STATUS_CHANGE_CORRECTED",
            card.card_reference,
            f"Status change {change.status_change_reference} corrected: {note}",
            dispute_reference=change.linked_dispute_reference,
            references={"status_change_reference": change.status_change_reference},
        )
        return {
            "status_change": self._status_change_payload(change),
            "card": self._card_payload(card),
        }

    # -- dispute lifecycle --------------------------------------------------

    def _validate_snapshot(
        self,
        card: CardProtectionRecord,
        transaction_reference: str,
        merchant_name: str,
        amount: float,
        transaction_date: str,
        billing_state: str,
        posting_date: Optional[str],
        statement_reference: Optional[str],
        statement_date: Optional[str],
        merchant_category_code: Optional[str],
        card_transaction_revision: Optional[int],
    ) -> dict:
        """Validate the CardBook facts handed over at open or correction."""
        today = self._local_today()
        if not isinstance(transaction_reference, str) or not transaction_reference.strip():
            return _refusal(
                "invalid_request", "transaction_reference is required.", "transaction_reference"
            )
        if not isinstance(merchant_name, str):
            return _refusal(
                "invalid_merchant_name", "merchant_name must be a string.", "merchant_name"
            )
        amount_decimal = _amount_decimal(amount)
        if amount_decimal is None:
            return _refusal(
                "invalid_amount",
                "amount must be a finite decimal USD number.",
                "amount",
            )
        if not amount_decimal > 0:
            return _refusal(
                "invalid_amount", "amount must be greater than 0.", "amount"
            )
        rounded_amount = _money(float(amount_decimal))
        if rounded_amount < 0.01:
            return _refusal(
                "invalid_amount",
                "amount must be at least 0.01 USD after rounding to whole cents.",
                "amount",
            )
        if isinstance(transaction_date, str) and transaction_date.strip():
            try:
                tx_date = _parse_date(transaction_date)
            except ValueError:
                return _refusal(
                    "invalid_transaction_date",
                    "transaction_date must be an ISO date written as YYYY-MM-DD.",
                    "transaction_date",
                )
        else:
            return _refusal(
                "invalid_transaction_date",
                "transaction_date must be an ISO date written as YYYY-MM-DD.",
                "transaction_date",
            )
        if tx_date > today:
            return _refusal(
                "future_transaction_date",
                f"transaction_date {tx_date.isoformat()} is after the current local date "
                f"{today.isoformat()}.",
                "transaction_date",
            )
        if billing_state not in ("UNBILLED", "STATEMENT"):
            return _refusal(
                "invalid_billing_state",
                "billing_state must be UNBILLED or STATEMENT.",
                "billing_state",
            )
        post_date = None
        if posting_date is not None:
            if not isinstance(posting_date, str) or not posting_date.strip():
                return _refusal(
                    "invalid_posting_date",
                    "posting_date must be an ISO date written as YYYY-MM-DD.",
                    "posting_date",
                )
            try:
                post_date = _parse_date(posting_date)
            except ValueError:
                return _refusal(
                    "invalid_posting_date",
                    "posting_date must be an ISO date written as YYYY-MM-DD.",
                    "posting_date",
                )
            if post_date > today:
                return _refusal(
                    "future_posting_date",
                    f"posting_date {post_date.isoformat()} is after the current local date "
                    f"{today.isoformat()}.",
                    "posting_date",
                )
            if post_date < tx_date:
                return _refusal(
                    "posting_date_before_transaction",
                    f"posting_date {post_date.isoformat()} precedes transaction_date "
                    f"{tx_date.isoformat()}.",
                    "posting_date",
                )
        stmt_date = None
        if billing_state == "STATEMENT":
            if not isinstance(statement_reference, str) or not statement_reference.strip():
                return _refusal(
                    "statement_reference_required",
                    "statement_reference is required when billing_state is STATEMENT.",
                    "statement_reference",
                )
            if not isinstance(statement_date, str) or not statement_date.strip():
                return _refusal(
                    "statement_date_required",
                    "statement_date is required when billing_state is STATEMENT.",
                    "statement_date",
                )
            try:
                stmt_date = _parse_date(statement_date)
            except ValueError:
                return _refusal(
                    "invalid_statement_date",
                    "statement_date must be an ISO date written as YYYY-MM-DD.",
                    "statement_date",
                )
            if stmt_date > today:
                return _refusal(
                    "future_statement_date",
                    f"statement_date {stmt_date.isoformat()} is after the current local date "
                    f"{today.isoformat()}.",
                    "statement_date",
                )
            if stmt_date < tx_date:
                return _refusal(
                    "statement_date_before_transaction",
                    f"statement_date {stmt_date.isoformat()} precedes transaction_date "
                    f"{tx_date.isoformat()}.",
                    "statement_date",
                )
        elif statement_reference is not None or statement_date is not None:
            return _refusal(
                "statement_facts_not_allowed",
                "statement_reference and statement_date apply only when billing_state is STATEMENT; "
                "supply UNBILLED with no statement facts.",
                "billing_state",
            )
        if merchant_category_code is not None and (
            not isinstance(merchant_category_code, str) or not merchant_category_code.strip()
        ):
            return _refusal(
                "invalid_merchant_category_code",
                "merchant_category_code must be a four-digit MCC string when supplied.",
                "merchant_category_code",
            )
        if card_transaction_revision is not None and (
            isinstance(card_transaction_revision, bool)
            or not isinstance(card_transaction_revision, int)
            or card_transaction_revision < 1
        ):
            return _refusal(
                "invalid_card_transaction_revision",
                "card_transaction_revision must be an integer of 1 or more.",
                "card_transaction_revision",
            )
        return {
            "snapshot": DisputedTransactionSnapshot(
                transaction_reference=transaction_reference,
                card_reference=card.card_reference,
                last4=card.last4,
                merchant_name=merchant_name,
                merchant_category_code=merchant_category_code,
                amount=rounded_amount,
                transaction_date=tx_date.isoformat(),
                posting_date=post_date.isoformat() if post_date else None,
                billing_state=billing_state,
                statement_reference=statement_reference if billing_state == "STATEMENT" else None,
                statement_date=stmt_date.isoformat() if stmt_date else None,
                card_transaction_revision=card_transaction_revision,
                captured_at=self.config.current_time,
            )
        }

    def _notice_deadline(self, snapshot: DisputedTransactionSnapshot) -> Optional[str]:
        if snapshot.billing_state != "STATEMENT" or snapshot.statement_date is None:
            return None
        base = _parse_date(snapshot.statement_date)
        return (base + timedelta(days=NOTICE_WINDOW_DAYS)).isoformat()

    @tool
    def open_dispute(
        self,
        card_reference: str,
        transaction_reference: str,
        merchant_name: str,
        amount: float,
        transaction_date: str,
        billing_state: Literal["UNBILLED", "STATEMENT"],
        reason_code: Literal[
            "NOT_RECOGNIZED",
            "DUPLICATE_CHARGE",
            "INCORRECT_AMOUNT",
            "GOODS_NOT_RECEIVED",
            "GOODS_NOT_AS_DESCRIBED",
            "CANCELLED_SUBSCRIPTION",
            "CREDIT_NOT_PROCESSED",
            "OTHER",
        ],
        description: str,
        disputed_amount: Optional[float] = None,
        posting_date: Optional[str] = None,
        statement_reference: Optional[str] = None,
        statement_date: Optional[str] = None,
        merchant_category_code: Optional[str] = None,
        card_transaction_revision: Optional[int] = None,
    ) -> dict:
        """Open a billing-error dispute on one CardBook card transaction.

        Snapshots the handed-over merchant, amount and date facts, derives notice_deadline
        (statement_date + 60 days) when the item is billed, and returns the dispute_reference
        the treasurer records against that transaction in CardBook. A transaction that already
        has a retained snapshot is refused when the supplied transaction_date, statement_date or
        amount differ from it, so a passed notice window cannot be re-keyed; a CLOSED dispute
        leaves the transaction free for one reopen on the same facts.

        Args:
            card_reference: The household card the charge belongs to.
            transaction_reference: CardBook transaction reference; binds the dispute for life.
            merchant_name: Merchant name exactly as CardBook shows it.
            amount: Full posted amount in decimal USD, greater than 0.
            transaction_date: ISO date of the charge, YYYY-MM-DD, not after today.
            billing_state: UNBILLED for an item not yet on a statement, or STATEMENT when billed.
            reason_code: NOT_RECOGNIZED, DUPLICATE_CHARGE, INCORRECT_AMOUNT, GOODS_NOT_RECEIVED,
                GOODS_NOT_AS_DESCRIBED, CANCELLED_SUBSCRIPTION, CREDIT_NOT_PROCESSED, or OTHER.
            description: The treasurer's account of the billing error, at most 500 characters.
            disputed_amount: Decimal USD being disputed; defaults to amount.
            posting_date: Optional ISO date the charge posted.
            statement_reference: CardBook statement reference; required when STATEMENT.
            statement_date: ISO statement close date; required when STATEMENT.
            merchant_category_code: Optional four-digit MCC as CardBook stores it.
            card_transaction_revision: Optional CardBook revision number.

        Returns:
            dict: dispute (dispute_reference, status UNSUBMITTED, notice_deadline,
            card_status_at_open, deadline_state, the snapshot and empty evidence/history) and
            card (open_dispute_count, dispute_count).
        """
        if not isinstance(card_reference, str) or not card_reference.strip():
            return _refusal("invalid_request", "card_reference is required.", "card_reference")
        card = self._card(card_reference)
        if card is None:
            return _refusal(
                "card_not_found",
                "No household card matches that card_reference.",
                "card_reference",
            )
        if reason_code not in DISPUTE_REASON_CODES:
            return _refusal(
                "invalid_reason_code",
                f"reason_code must be one of {', '.join(DISPUTE_REASON_CODES)}.",
                "reason_code",
            )
        if not isinstance(description, str):
            return _refusal(
                "invalid_description", "description must be a string.", "description"
            )
        if len(description) > 500:
            return _refusal(
                "invalid_description",
                "description must be at most 500 characters.",
                "description",
            )
        built = self._validate_snapshot(
            card,
            transaction_reference,
            merchant_name,
            amount,
            transaction_date,
            billing_state,
            posting_date,
            statement_reference,
            statement_date,
            merchant_category_code,
            card_transaction_revision,
        )
        if "error" in built:
            return built
        snapshot = built["snapshot"]
        if disputed_amount is None:
            disputed = snapshot.amount
        else:
            if _amount_decimal(disputed_amount) is None:
                return _refusal(
                    "invalid_disputed_amount",
                    "disputed_amount must be a finite decimal USD number.",
                    "disputed_amount",
                )
            disputed = _money(float(disputed_amount))
            if disputed > snapshot.amount:
                return _refusal(
                    "amount_exceeds_transaction",
                    f"disputed_amount {disputed:.2f} cannot exceed the transaction amount of "
                    f"{snapshot.amount:.2f}.",
                    "disputed_amount",
                )
        if disputed < 0.01:
            return _refusal(
                "invalid_disputed_amount",
                "disputed_amount must be at least 0.01 USD after rounding to whole cents.",
                "disputed_amount",
            )
        for existing in self.config.disputes.values():
            if (
                existing.transaction.transaction_reference == snapshot.transaction_reference
                and existing.status in LIVE_DISPUTE_STATUSES
            ):
                return _refusal(
                    "dispute_already_open",
                    f"A live dispute already exists on transaction "
                    f"{snapshot.transaction_reference}: {existing.dispute_reference}.",
                    "transaction_reference",
                )
        prior_rows = sorted(
            (
                d
                for d in self.config.disputes.values()
                if d.transaction.transaction_reference == snapshot.transaction_reference
            ),
            key=lambda d: (d.opened_at, d.dispute_reference),
        )
        if prior_rows:
            prior = prior_rows[-1].transaction
            conflicts: List[str] = []
            if prior.transaction_date != snapshot.transaction_date:
                conflicts.append(
                    f"transaction_date {snapshot.transaction_date} vs retained "
                    f"{prior.transaction_date}"
                )
            if prior.statement_date != snapshot.statement_date:
                conflicts.append(
                    f"statement_date {snapshot.statement_date or 'null'} vs retained "
                    f"{prior.statement_date or 'null'}"
                )
            prior_amount = _amount_decimal(prior.amount)
            if prior_amount is None or _money(float(prior_amount)) != snapshot.amount:
                conflicts.append(
                    f"amount {snapshot.amount:.2f} vs retained {prior.amount}"
                )
            if conflicts:
                return _refusal(
                    "transaction_facts_conflict",
                    f"Transaction {snapshot.transaction_reference} already has a retained CardBook "
                    f"snapshot on dispute {prior_rows[-1].dispute_reference} and the supplied facts "
                    "conflict: " + "; ".join(conflicts) + ". Reopen with the CardBook facts already "
                    "on file; a revised CardBook transaction is corrected through correct_dispute "
                    "while a dispute on it is UNSUBMITTED.",
                    "transaction_reference",
                )
        seq = self._next_seq("dispute_seq")
        reference = f"DSP-{seq:06d}"
        while reference in self.config.disputes:
            seq = self._next_seq("dispute_seq")
            reference = f"DSP-{seq:06d}"
        dispute = Dispute(
            dispute_reference=reference,
            card_reference=card.card_reference,
            transaction=snapshot,
            reason_code=reason_code,
            description=description,
            disputed_amount=disputed,
            status="UNSUBMITTED",
            opened_at=self.config.current_time,
            notice_deadline=self._notice_deadline(snapshot),
            card_status_at_open=card.status,
        )
        self.config.disputes[reference] = dispute
        self._recount(card.card_reference)
        self._event(
            "DISPUTE_OPENED",
            card.card_reference,
            f"Dispute opened on {snapshot.transaction_reference} for {disputed:.2f} USD: {reason_code}",
            dispute_reference=reference,
            transaction_reference=snapshot.transaction_reference,
            references={"dispute_reference": reference, "reason_code": reason_code},
        )
        return {
            "dispute": self._dispute_payload(dispute),
            "card": self._card_payload(card),
        }

    @tool
    def get_dispute(self, dispute_reference: str) -> dict:
        """Read one dispute in full by its dispute_reference.

        Args:
            dispute_reference: The dispute to read, from open_dispute or list_disputes.

        Returns:
            dict: the snapshot facts, reason, disputed amount, status, opened/submitted
            timestamps, notice_deadline, acknowledgement_due_at, resolution_due_at,
            deadline_state (derived now), card_status_at_open versus card_status_now, evidence
            including withdrawn items, outcome_history and revision history.
        """
        if not isinstance(dispute_reference, str) or not dispute_reference.strip():
            return _refusal(
                "invalid_request", "dispute_reference is required.", "dispute_reference"
            )
        dispute = self._dispute(dispute_reference)
        if dispute is None:
            return _refusal(
                "dispute_not_found",
                "No dispute matches that dispute_reference.",
                "dispute_reference",
            )
        return self._dispute_payload(dispute)

    @tool
    def list_disputes(
        self,
        card_reference: Optional[str] = None,
        status: Optional[Literal["UNSUBMITTED", "SUBMITTED", "WON", "LOST", "CLOSED"]] = None,
        transaction_reference: Optional[str] = None,
        reason_code: Optional[str] = None,
        opened_from: Optional[str] = None,
        opened_to: Optional[str] = None,
        deadline_state: Optional[str] = None,
        limit: int = 25,
        offset: int = 0,
    ) -> dict:
        """List disputes filtered by card, status, transaction, reason, open date or deadline state.

        Args:
            card_reference: Restrict to one household card.
            status: UNSUBMITTED, SUBMITTED, WON, LOST, or CLOSED.
            transaction_reference: Restrict to disputes on one CardBook transaction, closed ones
                included.
            reason_code: One dispute reason code from the catalog.
            opened_from: Inclusive ISO date lower bound on opened_at, local America/Chicago date.
            opened_to: Inclusive ISO date upper bound on opened_at, local America/Chicago date.
            deadline_state: NOTICE_WINDOW_OPEN, NOTICE_DEADLINE_PASSED, WITHIN_RESOLUTION_WINDOW,
                RESOLUTION_OVERDUE, or TERMINAL, derived now.
            limit: Maximum rows returned, 1-50; defaults to 25.
            offset: Rows to skip for pagination; defaults to 0.

        Returns:
            dict: items (dispute_reference, card_reference, transaction_reference, merchant_name,
            reason_code, disputed_amount, status, opened_at, notice_deadline, deadline_state),
            total, limit and offset, newest opened first.
        """
        if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= 50:
            return _refusal("invalid_limit", "limit must be an integer from 1 to 50.", "limit")
        if isinstance(offset, bool) or not isinstance(offset, int) or offset < 0:
            return _refusal("invalid_offset", "offset must be an integer of 0 or more.", "offset")
        if status is not None and status not in DISPUTE_STATUSES:
            return _refusal(
                "invalid_status",
                f"status must be one of {', '.join(DISPUTE_STATUSES)}.",
                "status",
            )
        if reason_code is not None and reason_code not in DISPUTE_REASON_CODES:
            return _refusal(
                "invalid_reason_code",
                f"reason_code must be one of {', '.join(DISPUTE_REASON_CODES)}.",
                "reason_code",
            )
        if deadline_state is not None and deadline_state not in DEADLINE_STATES:
            return _refusal(
                "invalid_deadline_state",
                f"deadline_state must be one of {', '.join(DEADLINE_STATES)}.",
                "deadline_state",
            )
        bounds: List[date] = []
        for name, value in (("opened_from", opened_from), ("opened_to", opened_to)):
            if value is None:
                continue
            if not isinstance(value, str) or not value.strip():
                return _refusal(
                    f"invalid_{name}", f"{name} must be an ISO date written as YYYY-MM-DD.", name
                )
            try:
                bounds.append(_parse_date(value))
            except ValueError:
                return _refusal(
                    f"invalid_{name}", f"{name} must be an ISO date written as YYYY-MM-DD.", name
                )
        rows = list(self.config.disputes.values())
        if card_reference is not None:
            rows = [d for d in rows if d.card_reference == card_reference]
        if status is not None:
            rows = [d for d in rows if d.status == status]
        if transaction_reference is not None:
            rows = [
                d
                for d in rows
                if d.transaction.transaction_reference == transaction_reference
            ]
        if reason_code is not None:
            rows = [d for d in rows if d.reason_code == reason_code]
        if opened_from is not None:
            rows = [d for d in rows if _local_date(_parse_instant(d.opened_at)) >= bounds[0]]
        if opened_to is not None:
            upper = bounds[-1]
            rows = [d for d in rows if _local_date(_parse_instant(d.opened_at)) <= upper]
        if deadline_state is not None:
            rows = [d for d in rows if self._deadline_state(d) == deadline_state]
        rows.sort(key=lambda d: (d.opened_at, d.dispute_reference), reverse=True)
        total = len(rows)
        page = rows[offset : offset + limit]
        return {
            "items": [self._dispute_summary(d) for d in page],
            "total": total,
            "limit": limit,
            "offset": offset,
        }

    @tool
    def add_dispute_evidence(
        self,
        dispute_reference: str,
        kind: Literal[
            "RECEIPT",
            "STATEMENT_COPY",
            "MERCHANT_CORRESPONDENCE",
            "CANCELLATION_POLICY",
            "RETURN_POLICY",
            "SHIPPING_TRACKING",
            "WRITTEN_EXPLANATION",
            "OTHER",
        ],
        description: str,
        document_reference: Optional[str] = None,
        supplied_at: Optional[str] = None,
    ) -> dict:
        """Record one supporting evidence item on an open or submitted dispute.

        Evidence is required before submission and may still arrive after submission. Items are
        retired by withdraw_dispute_evidence and never deleted.

        Args:
            dispute_reference: The dispute to evidence.
            kind: RECEIPT, STATEMENT_COPY, MERCHANT_CORRESPONDENCE, CANCELLATION_POLICY,
                RETURN_POLICY, SHIPPING_TRACKING, WRITTEN_EXPLANATION, or OTHER.
            description: What the item shows, in the treasurer's words.
            document_reference: Optional opaque reference to the treasurer's stored document.
            supplied_at: ISO 8601 date-time the item was supplied; defaults to current_time and
                may not be in the future or before the dispute opened.

        Returns:
            dict: evidence (the new EV reference with its kind and supplied_at) and dispute
            (dispute_reference, status, live_evidence_count).
        """
        if not isinstance(dispute_reference, str) or not dispute_reference.strip():
            return _refusal(
                "invalid_request", "dispute_reference is required.", "dispute_reference"
            )
        dispute = self._dispute(dispute_reference)
        if dispute is None:
            return _refusal(
                "dispute_not_found",
                "No dispute matches that dispute_reference.",
                "dispute_reference",
            )
        if dispute.status not in LIVE_DISPUTE_STATUSES:
            return _refusal(
                "dispute_terminal",
                f"Dispute {dispute.dispute_reference} is {dispute.status}; evidence cannot be added "
                "to a WON, LOST or CLOSED dispute.",
                "dispute_reference",
            )
        if kind not in EVIDENCE_KINDS:
            return _refusal(
                "invalid_kind",
                f"kind must be one of {', '.join(EVIDENCE_KINDS)}.",
                "kind",
            )
        if not isinstance(description, str) or not description.strip():
            return _refusal(
                "invalid_description", "description is required.", "description"
            )
        if supplied_at is None:
            instant = self._now()
        else:
            if not isinstance(supplied_at, str) or not supplied_at.strip():
                return _refusal(
                    "invalid_supplied_at",
                    "supplied_at must be an ISO 8601 date-time string.",
                    "supplied_at",
                )
            try:
                instant = _parse_instant(supplied_at)
            except ValueError:
                return _refusal(
                    "invalid_supplied_at",
                    "supplied_at must be an ISO 8601 date-time string.",
                    "supplied_at",
                )
        if instant > self._now():
            return _refusal(
                "future_supplied_at",
                f"supplied_at {_iso(instant)} is after current_time {self.config.current_time}.",
                "supplied_at",
            )
        if instant < _parse_instant(dispute.opened_at):
            return _refusal(
                "supplied_at_before_open",
                f"supplied_at {_iso(instant)} precedes the dispute opening at {dispute.opened_at}.",
                "supplied_at",
            )
        seq = self._next_seq("evidence_seq")
        reference = f"EV-{seq:06d}"
        while reference in self.config.evidence:
            seq = self._next_seq("evidence_seq")
            reference = f"EV-{seq:06d}"
        item = DisputeEvidence(
            evidence_reference=reference,
            dispute_reference=dispute.dispute_reference,
            kind=kind,
            description=description,
            document_reference=document_reference,
            supplied_at=_iso(instant),
        )
        self.config.evidence[reference] = item
        dispute.evidence.append(item)
        self._event(
            "EVIDENCE_ADDED",
            dispute.card_reference,
            f"Evidence {kind} added to {dispute.dispute_reference}.",
            dispute_reference=dispute.dispute_reference,
            transaction_reference=dispute.transaction.transaction_reference,
            references={"evidence_reference": reference, "kind": kind},
        )
        return {
            "evidence": self._evidence_payload(item),
            "dispute": {
                "dispute_reference": dispute.dispute_reference,
                "status": dispute.status,
                "live_evidence_count": len(self._live_evidence(dispute)),
            },
        }

    @tool
    def withdraw_dispute_evidence(self, evidence_reference: str, withdraw_reason: str) -> dict:
        """Retire a wrong or duplicate evidence item without deleting it.

        A submitted dispute may not be left with zero live evidence.

        Args:
            evidence_reference: The evidence item to retire, from get_dispute or
                add_dispute_evidence.
            withdraw_reason: Why the item is being retired; required and non-blank.

        Returns:
            dict: evidence (the retired item with withdrawn_at and withdraw_reason, still
            readable in get_dispute) and dispute (dispute_reference, status,
            live_evidence_count).
        """
        if not isinstance(evidence_reference, str) or not evidence_reference.strip():
            return _refusal(
                "invalid_request", "evidence_reference is required.", "evidence_reference"
            )
        stored = self.config.evidence.get(evidence_reference)
        if stored is None:
            return _refusal(
                "evidence_not_found",
                "No evidence item matches that evidence_reference.",
                "evidence_reference",
            )
        if not isinstance(withdraw_reason, str) or not withdraw_reason.strip():
            return _refusal(
                "invalid_withdraw_reason",
                "withdraw_reason is required and may not be blank.",
                "withdraw_reason",
            )
        dispute = self._dispute(stored.dispute_reference)
        if dispute is None:
            return _refusal(
                "dispute_not_found",
                "The evidence item's dispute no longer exists.",
                "evidence_reference",
            )
        if dispute.status not in LIVE_DISPUTE_STATUSES:
            return _refusal(
                "dispute_terminal",
                f"Dispute {dispute.dispute_reference} is {dispute.status}; evidence cannot be withdrawn "
                "once the dispute is WON, LOST or CLOSED.",
                "dispute_reference",
            )
        live_now = self._live_evidence(dispute)
        if stored.withdrawn_at is not None:
            return _refusal(
                "evidence_already_withdrawn",
                "That evidence item is already withdrawn.",
                "evidence_reference",
            )
        if dispute.status == "SUBMITTED" and len(live_now) <= 1:
            return _refusal(
                "last_evidence_item",
                f"Dispute {dispute.dispute_reference} is SUBMITTED and this is its only live evidence "
                "item; add a replacement before withdrawing it.",
                "evidence_reference",
            )
        stored.withdrawn_at = self.config.current_time
        stored.withdraw_reason = withdraw_reason
        for row in dispute.evidence:
            if row.evidence_reference == stored.evidence_reference:
                row.withdrawn_at = stored.withdrawn_at
                row.withdraw_reason = stored.withdraw_reason
        self._event(
            "EVIDENCE_WITHDRAWN",
            dispute.card_reference,
            f"Evidence {stored.evidence_reference} withdrawn: {withdraw_reason}",
            dispute_reference=dispute.dispute_reference,
            transaction_reference=dispute.transaction.transaction_reference,
            references={"evidence_reference": stored.evidence_reference},
        )
        return {
            "evidence": self._evidence_payload(stored),
            "dispute": {
                "dispute_reference": dispute.dispute_reference,
                "status": dispute.status,
                "live_evidence_count": len(self._live_evidence(dispute)),
            },
        }

    @tool
    def submit_dispute(
        self,
        dispute_reference: str,
        submitted_at: Optional[str] = None,
        network_case_reference: Optional[str] = None,
        note: Optional[str] = None,
    ) -> dict:
        """Submit an evidenced dispute to the issuer and start the acknowledgement and resolution clocks.

        Requires at least one live evidence item and a submission on or before notice_deadline when
        that deadline is set. A frozen or blocked card does not prevent submission.

        Args:
            dispute_reference: The dispute to submit, from open_dispute or list_disputes.
            submitted_at: ISO 8601 date-time of submission; defaults to current_time, may not be
                in the future or before opened_at.
            network_case_reference: Optional opaque issuer or network case key.
            note: Optional note recorded on the submission event.

        Returns:
            dict: dispute (status SUBMITTED, submitted_at, notice_deadline,
            acknowledgement_due_at, resolution_due_at, network_case_reference, deadline_state,
            live_evidence_count). After the notice window the recovery is close_dispute with
            DEADLINE_PASSED.
        """
        if not isinstance(dispute_reference, str) or not dispute_reference.strip():
            return _refusal(
                "invalid_request", "dispute_reference is required.", "dispute_reference"
            )
        dispute = self._dispute(dispute_reference)
        if dispute is None:
            return _refusal(
                "dispute_not_found",
                "No dispute matches that dispute_reference.",
                "dispute_reference",
            )
        if dispute.status != "UNSUBMITTED":
            return _refusal(
                "invalid_dispute_status",
                f"Dispute {dispute.dispute_reference} is {dispute.status}; only an UNSUBMITTED "
                "dispute can be submitted.",
                "dispute_reference",
            )
        if not self._live_evidence(dispute):
            return _refusal(
                "evidence_required",
                "A dispute needs at least one live evidence item before submission.",
                "dispute_reference",
            )
        if submitted_at is None:
            instant = self._now()
        else:
            if not isinstance(submitted_at, str) or not submitted_at.strip():
                return _refusal(
                    "invalid_submitted_at",
                    "submitted_at must be an ISO 8601 date-time string.",
                    "submitted_at",
                )
            try:
                instant = _parse_instant(submitted_at)
            except ValueError:
                return _refusal(
                    "invalid_submitted_at",
                    "submitted_at must be an ISO 8601 date-time string.",
                    "submitted_at",
                )
        if instant > self._now():
            return _refusal(
                "future_submitted_at",
                f"submitted_at {_iso(instant)} is after current_time {self.config.current_time}.",
                "submitted_at",
            )
        if instant < _parse_instant(dispute.opened_at):
            return _refusal(
                "submitted_at_before_open",
                f"submitted_at {_iso(instant)} precedes the dispute opening at {dispute.opened_at}.",
                "submitted_at",
            )
        if dispute.notice_deadline is not None:
            deadline = _parse_date(dispute.notice_deadline)
            if _local_date(instant) > deadline:
                return _refusal(
                    "notice_deadline_passed",
                    f"The Reg Z notice window closed on {dispute.notice_deadline}; close the dispute "
                    "with close_reason_code DEADLINE_PASSED instead.",
                    "dispute_reference",
                )
        dispute.status = "SUBMITTED"
        dispute.submitted_at = _iso(instant)
        dispute.acknowledgement_due_at = _iso(instant + timedelta(days=ACKNOWLEDGEMENT_DAYS))
        dispute.resolution_due_at = _iso(_resolution_due(instant))
        if network_case_reference is not None:
            dispute.network_case_reference = network_case_reference
        self._event(
            "DISPUTE_SUBMITTED",
            dispute.card_reference,
            note
            if isinstance(note, str) and note.strip()
            else f"Submitted with {len(self._live_evidence(dispute))} live evidence item(s).",
            dispute_reference=dispute.dispute_reference,
            transaction_reference=dispute.transaction.transaction_reference,
            references={
                "network_case_reference": dispute.network_case_reference or "",
                "acknowledgement_due_at": dispute.acknowledgement_due_at,
                "resolution_due_at": dispute.resolution_due_at or "",
            },
        )
        payload = self._dispute_payload(dispute)
        return {
            "dispute": {
                "dispute_reference": payload["dispute_reference"],
                "status": payload["status"],
                "submitted_at": payload["submitted_at"],
                "notice_deadline": payload["notice_deadline"],
                "acknowledgement_due_at": payload["acknowledgement_due_at"],
                "resolution_due_at": payload["resolution_due_at"],
                "network_case_reference": payload["network_case_reference"],
                "deadline_state": payload["deadline_state"],
                "live_evidence_count": payload["live_evidence_count"],
            }
        }

    @tool
    def record_dispute_outcome(
        self,
        dispute_reference: str,
        outcome: Literal["WON", "LOST"],
        amount_recovered: float,
        decided_at: Optional[str] = None,
        network_case_reference: Optional[str] = None,
        credit_transaction_reference: Optional[str] = None,
        note: Optional[str] = None,
        supersedes_outcome_reference: Optional[str] = None,
        correction_reason: Optional[str] = None,
    ) -> dict:
        """Record the issuer's decision on a submitted dispute, or supersede a wrong earlier decision.

        A first decision requires status SUBMITTED. To correct a recorded decision, also supply
        supersedes_outcome_reference plus correction_reason; the prior entry stays readable as
        superseded and a stale credit_transaction_reference is cleared unless the replacement
        supplies one. A decision recorded after resolution_due_at still succeeds with
        resolution_late true.

        Args:
            dispute_reference: The dispute being decided, from get_dispute or list_disputes.
            outcome: WON or LOST.
            amount_recovered: Decimal USD recovered; 0 when LOST, otherwise at most
                disputed_amount.
            decided_at: ISO 8601 date-time of the decision; defaults to current_time, not before
                submitted_at and not in the future.
            network_case_reference: Optional opaque issuer or network case key.
            credit_transaction_reference: Optional CardBook reference for an observed credit.
            note: Optional note describing the decision.
            supersedes_outcome_reference: Correction only: the outcome_reference being replaced.
            correction_reason: Correction only: why the recorded outcome was wrong.

        Returns:
            dict: dispute (status WON or LOST, outcome, decided_at, amount_recovered,
            resolution_due_at, resolution_late, deadline_state, outcome_history) and card
            (status and dispute counts).
        """
        if not isinstance(dispute_reference, str) or not dispute_reference.strip():
            return _refusal(
                "invalid_request", "dispute_reference is required.", "dispute_reference"
            )
        dispute = self._dispute(dispute_reference)
        if dispute is None:
            return _refusal(
                "dispute_not_found",
                "No dispute matches that dispute_reference.",
                "dispute_reference",
            )
        if outcome not in ("WON", "LOST"):
            return _refusal(
                "invalid_outcome", "outcome must be WON or LOST.", "outcome"
            )
        if dispute.status == "CLOSED":
            return _refusal(
                "dispute_terminal",
                f"Dispute {dispute.dispute_reference} is CLOSED; a closed dispute cannot receive an "
                "outcome.",
                "dispute_reference",
            )
        superseded_entry: Optional[OutcomeEntry] = None
        if supersedes_outcome_reference is not None:
            if dispute.status not in ("WON", "LOST"):
                return _refusal(
                    "invalid_dispute_status",
                    f"Dispute {dispute.dispute_reference} is {dispute.status}; a supersession requires "
                    "an already recorded WON or LOST outcome.",
                    "dispute_reference",
                )
            for entry in dispute.outcome_history:
                if entry.outcome_reference == supersedes_outcome_reference:
                    superseded_entry = entry
                    break
            if superseded_entry is None:
                return _refusal(
                    "outcome_not_found",
                    "No outcome_history entry matches that supersedes_outcome_reference.",
                    "supersedes_outcome_reference",
                )
            if superseded_entry.superseded:
                return _refusal(
                    "outcome_already_superseded",
                    f"Outcome {superseded_entry.outcome_reference} was already superseded.",
                    "supersedes_outcome_reference",
                )
            if not isinstance(correction_reason, str) or not correction_reason.strip():
                return _refusal(
                    "correction_reason_required",
                    "correction_reason is required when superseding an earlier outcome.",
                    "correction_reason",
                )
        else:
            if dispute.status != "SUBMITTED":
                return _refusal(
                    "invalid_dispute_status",
                    f"Dispute {dispute.dispute_reference} is {dispute.status}; a first decision requires "
                    "status SUBMITTED. To correct a recorded decision supply "
                    "supersedes_outcome_reference and correction_reason.",
                    "dispute_reference",
                )
            if correction_reason is not None:
                return _refusal(
                    "supersedes_required",
                    "correction_reason applies only when supersedes_outcome_reference is supplied.",
                    "supersedes_outcome_reference",
                )
        if _amount_decimal(amount_recovered) is None:
            return _refusal(
                "invalid_amount_recovered",
                "amount_recovered must be a finite decimal USD number.",
                "amount_recovered",
            )
        recovered = _money(float(amount_recovered))
        if recovered == 0:
            recovered = 0.0
        if recovered < 0:
            return _refusal(
                "invalid_amount_recovered",
                "amount_recovered must be 0 or more.",
                "amount_recovered",
            )
        if recovered > dispute.disputed_amount:
            return _refusal(
                "amount_exceeds_disputed",
                f"amount_recovered cannot exceed the disputed amount of "
                f"{dispute.disputed_amount:.2f}.",
                "amount_recovered",
            )
        if outcome == "LOST" and recovered != 0:
            return _refusal(
                "recovered_on_lost",
                "amount_recovered must be 0 when outcome is LOST.",
                "amount_recovered",
            )
        if decided_at is None:
            instant = self._now()
        else:
            if not isinstance(decided_at, str) or not decided_at.strip():
                return _refusal(
                    "invalid_decided_at",
                    "decided_at must be an ISO 8601 date-time string.",
                    "decided_at",
                )
            try:
                instant = _parse_instant(decided_at)
            except ValueError:
                return _refusal(
                    "invalid_decided_at",
                    "decided_at must be an ISO 8601 date-time string.",
                    "decided_at",
                )
        if instant > self._now():
            return _refusal(
                "future_decided_at",
                f"decided_at {_iso(instant)} is after current_time {self.config.current_time}.",
                "decided_at",
            )
        if dispute.submitted_at is not None and instant < _parse_instant(dispute.submitted_at):
            return _refusal(
                "decided_before_submitted",
                f"decided_at {_iso(instant)} precedes submitted_at {dispute.submitted_at}.",
                "decided_at",
            )
        seq = self._next_seq("outcome_seq")
        entry = OutcomeEntry(
            outcome_reference=f"OUT-{seq:06d}",
            outcome=outcome,
            decided_at=_iso(instant),
            amount_recovered=recovered,
            network_case_reference=network_case_reference,
            credit_transaction_reference=credit_transaction_reference,
            note=note,
            correction_reason=correction_reason,
        )
        while any(o.outcome_reference == entry.outcome_reference for o in dispute.outcome_history):
            seq = self._next_seq("outcome_seq")
            entry.outcome_reference = f"OUT-{seq:06d}"
        if superseded_entry is not None:
            superseded_entry.superseded = True
            superseded_entry.correction_reason = correction_reason
        dispute.outcome_history.append(entry)
        dispute.outcome = outcome
        dispute.decided_at = entry.decided_at
        dispute.amount_recovered = recovered
        dispute.status = outcome
        if network_case_reference is not None:
            dispute.network_case_reference = network_case_reference
        if credit_transaction_reference is not None:
            dispute.credit_transaction_reference = credit_transaction_reference
        elif superseded_entry is not None:
            dispute.credit_transaction_reference = None
        if dispute.resolution_due_at is not None:
            dispute.resolution_late = instant > _parse_instant(dispute.resolution_due_at)
        else:
            dispute.resolution_late = False
        self._recount(dispute.card_reference)
        references = {"outcome_reference": entry.outcome_reference, "outcome": outcome}
        if superseded_entry is not None:
            references["superseded_outcome_reference"] = superseded_entry.outcome_reference
        self._event(
            "OUTCOME_SUPERSEDED" if superseded_entry is not None else "OUTCOME_RECORDED",
            dispute.card_reference,
            note
            if isinstance(note, str) and note.strip()
            else f"Outcome {outcome} recorded for {dispute.dispute_reference}.",
            dispute_reference=dispute.dispute_reference,
            transaction_reference=dispute.transaction.transaction_reference,
            references=references,
        )
        payload = self._dispute_payload(dispute)
        return {
            "dispute": {
                "dispute_reference": payload["dispute_reference"],
                "status": payload["status"],
                "outcome": payload["outcome"],
                "decided_at": payload["decided_at"],
                "amount_recovered": payload["amount_recovered"],
                "credit_transaction_reference": payload["credit_transaction_reference"],
                "resolution_due_at": payload["resolution_due_at"],
                "resolution_late": payload["resolution_late"],
                "deadline_state": payload["deadline_state"],
                "outcome_history": payload["outcome_history"],
            },
            "card": self._card_payload(self._card(dispute.card_reference)),
        }

    @tool
    def close_dispute(
        self,
        dispute_reference: str,
        close_reason_code: Literal[
            "WITHDRAWN_BY_TREASURER",
            "MISTAKEN_TRANSACTION",
            "MISTAKEN_AMOUNT",
            "DUPLICATE_DISPUTE",
            "MERCHANT_CREDIT_RECEIVED",
            "RESOLVED_INFORMALLY",
            "DEADLINE_PASSED",
            "OTHER",
        ],
        close_note: str,
        credit_transaction_reference: Optional[str] = None,
    ) -> dict:
        """Close an UNSUBMITTED or SUBMITTED dispute, freeing its transaction for a new dispute.

        This is the withdrawal path and the recovery path for a passed notice window
        (DEADLINE_PASSED is accepted only once the window has actually closed). WON and LOST
        are never closed; a wrong decision is corrected through record_dispute_outcome.

        Args:
            dispute_reference: The dispute to close, from get_dispute or list_disputes.
            close_reason_code: WITHDRAWN_BY_TREASURER, MISTAKEN_TRANSACTION, MISTAKEN_AMOUNT,
                DUPLICATE_DISPUTE, MERCHANT_CREDIT_RECEIVED, RESOLVED_INFORMALLY,
                DEADLINE_PASSED, or OTHER.
            close_note: The treasurer's explanation of the closure; required and non-blank.
            credit_transaction_reference: Optional CardBook reference for a merchant credit the
                treasurer observed; CardGuard never posts it.

        Returns:
            dict: dispute (status CLOSED, closed_at, close_reason_code, close_note,
            deadline_state TERMINAL, live_evidence_count) and card (open_dispute_count and
            dispute_count). Live evidence stays readable.
        """
        if not isinstance(dispute_reference, str) or not dispute_reference.strip():
            return _refusal(
                "invalid_request", "dispute_reference is required.", "dispute_reference"
            )
        dispute = self._dispute(dispute_reference)
        if dispute is None:
            return _refusal(
                "dispute_not_found",
                "No dispute matches that dispute_reference.",
                "dispute_reference",
            )
        if close_reason_code not in CLOSE_REASON_CODES:
            return _refusal(
                "invalid_close_reason_code",
                f"close_reason_code must be one of {', '.join(CLOSE_REASON_CODES)}.",
                "close_reason_code",
            )
        if not isinstance(close_note, str) or not close_note.strip():
            return _refusal(
                "invalid_close_note",
                "close_note is required and may not be blank.",
                "close_note",
            )
        if dispute.status in ("WON", "LOST"):
            return _refusal(
                "dispute_terminal",
                f"Dispute {dispute.dispute_reference} is {dispute.status}; a WON or LOST dispute cannot "
                "be closed. Correct the outcome with record_dispute_outcome instead.",
                "dispute_reference",
            )
        if dispute.status == "CLOSED":
            return _refusal(
                "dispute_terminal",
                f"Dispute {dispute.dispute_reference} is already CLOSED.",
                "dispute_reference",
            )
        if close_reason_code == "DEADLINE_PASSED":
            if self._deadline_state(dispute) != "NOTICE_DEADLINE_PASSED":
                return _refusal(
                    "deadline_not_passed",
                    "DEADLINE_PASSED applies only once the Reg Z notice window has closed; this "
                    "dispute's window is still open or it has no notice deadline.",
                    "close_reason_code",
                )
        dispute.status = "CLOSED"
        dispute.closed_at = self.config.current_time
        dispute.close_reason_code = close_reason_code
        dispute.close_note = close_note
        if credit_transaction_reference is not None:
            dispute.credit_transaction_reference = credit_transaction_reference
        self._recount(dispute.card_reference)
        self._event(
            "DISPUTE_CLOSED",
            dispute.card_reference,
            f"Closed: {close_reason_code} — {close_note}",
            dispute_reference=dispute.dispute_reference,
            transaction_reference=dispute.transaction.transaction_reference,
            references={"close_reason_code": close_reason_code},
        )
        payload = self._dispute_payload(dispute)
        return {
            "dispute": {
                "dispute_reference": payload["dispute_reference"],
                "status": payload["status"],
                "closed_at": payload["closed_at"],
                "close_reason_code": payload["close_reason_code"],
                "close_note": payload["close_note"],
                "credit_transaction_reference": payload["credit_transaction_reference"],
                "deadline_state": payload["deadline_state"],
                "live_evidence_count": payload["live_evidence_count"],
            },
            "card": self._card_payload(self._card(dispute.card_reference)),
        }

    @tool
    def correct_dispute(
        self,
        dispute_reference: str,
        reason_code_for_change: str,
        note: str,
        reason_code: Optional[str] = None,
        disputed_amount: Optional[float] = None,
        description: Optional[str] = None,
        merchant_name: Optional[str] = None,
        transaction_date: Optional[str] = None,
        card_transaction_revision: Optional[int] = None,
    ) -> dict:
        """Correct a mis-keyed value on an UNSUBMITTED dispute, keeping prior values readable.

        Only an UNSUBMITTED dispute is editable; once submitted the case belongs to the issuer and
        a wrong case is closed and reopened. The transaction_reference and card_reference can
        never be changed here.

        Args:
            dispute_reference: The unsubmitted dispute to correct, from get_dispute.
            reason_code_for_change: Why the correction is being made, recorded on the revision.
            note: Free-text detail of the correction, recorded on the revision.
            reason_code: Replacement dispute reason code from the catalog.
            disputed_amount: Replacement disputed amount in decimal USD, at least 0.01 after
                rounding to cents and at most the transaction amount.
            description: Replacement description, at most 500 characters.
            merchant_name: Corrected merchant name as CardBook now shows it.
            transaction_date: Corrected ISO transaction date, not after today and not after the
                retained statement_date.
            card_transaction_revision: Corrected CardBook revision number, 1 or more.

        Returns:
            dict: dispute (status UNSUBMITTED, revision incremented, corrected values,
            re-derived notice_deadline, the new transaction snapshot and the revisions list with
            the prior values).
        """
        if not isinstance(dispute_reference, str) or not dispute_reference.strip():
            return _refusal(
                "invalid_request", "dispute_reference is required.", "dispute_reference"
            )
        dispute = self._dispute(dispute_reference)
        if dispute is None:
            return _refusal(
                "dispute_not_found",
                "No dispute matches that dispute_reference.",
                "dispute_reference",
            )
        if dispute.status != "UNSUBMITTED":
            return _refusal(
                "dispute_not_editable",
                f"Dispute {dispute.dispute_reference} is {dispute.status}; only an UNSUBMITTED dispute "
                "can be corrected — close and reopen instead.",
                "dispute_reference",
            )
        if not isinstance(reason_code_for_change, str) or not reason_code_for_change.strip():
            return _refusal(
                "invalid_reason_code_for_change",
                "reason_code_for_change is required and may not be blank.",
                "reason_code_for_change",
            )
        if not isinstance(note, str) or not note.strip():
            return _refusal("invalid_note", "note is required and may not be blank.", "note")
        supplied = [
            reason_code,
            disputed_amount,
            description,
            merchant_name,
            transaction_date,
            card_transaction_revision,
        ]
        if all(value is None for value in supplied):
            return _refusal(
                "no_change_supplied",
                "Supply at least one of reason_code, disputed_amount, description, merchant_name, "
                "transaction_date or card_transaction_revision.",
                "reason_code",
            )
        card = self._card(dispute.card_reference)
        if card is None:
            return _refusal(
                "card_not_found", "The dispute's card no longer exists.", "dispute_reference"
            )
        snapshot = dispute.transaction
        new_reason = dispute.reason_code
        if reason_code is not None:
            if reason_code not in DISPUTE_REASON_CODES:
                return _refusal(
                    "invalid_reason_code",
                    f"reason_code must be one of {', '.join(DISPUTE_REASON_CODES)}.",
                    "reason_code",
                )
            new_reason = reason_code
        new_description = dispute.description
        if description is not None:
            if not isinstance(description, str):
                return _refusal(
                    "invalid_description", "description must be a string.", "description"
                )
            if len(description) > 500:
                return _refusal(
                    "invalid_description",
                    "description must be at most 500 characters.",
                    "description",
                )
            new_description = description
        new_disputed = dispute.disputed_amount
        if disputed_amount is not None:
            if _amount_decimal(disputed_amount) is None:
                return _refusal(
                    "invalid_disputed_amount",
                    "disputed_amount must be a finite decimal USD number.",
                    "disputed_amount",
                )
            new_disputed = _money(float(disputed_amount))
            if new_disputed < 0.01:
                return _refusal(
                    "invalid_disputed_amount",
                    "disputed_amount must be at least 0.01 USD after rounding to whole cents.",
                    "disputed_amount",
                )
            if new_disputed > snapshot.amount:
                return _refusal(
                    "amount_exceeds_transaction",
                    f"disputed_amount {new_disputed:.2f} cannot exceed the transaction amount of "
                    f"{snapshot.amount:.2f}.",
                    "disputed_amount",
                )
        built = self._validate_snapshot(
            card,
            snapshot.transaction_reference,
            merchant_name if merchant_name is not None else snapshot.merchant_name,
            snapshot.amount,
            transaction_date if transaction_date is not None else snapshot.transaction_date,
            snapshot.billing_state,
            snapshot.posting_date,
            snapshot.statement_reference,
            snapshot.statement_date,
            snapshot.merchant_category_code,
            card_transaction_revision
            if card_transaction_revision is not None
            else snapshot.card_transaction_revision,
        )
        if "error" in built:
            return built
        new_snapshot = built["snapshot"]
        new_deadline = self._notice_deadline(new_snapshot)
        prior_values: Dict[str, str] = {}
        if new_reason != dispute.reason_code:
            prior_values["reason_code"] = dispute.reason_code
        if new_description != dispute.description:
            prior_values["description"] = dispute.description
        if new_disputed != dispute.disputed_amount:
            prior_values["disputed_amount"] = f"{dispute.disputed_amount:.2f}"
        if new_snapshot.merchant_name != snapshot.merchant_name:
            prior_values["merchant_name"] = snapshot.merchant_name
        if new_snapshot.transaction_date != snapshot.transaction_date:
            prior_values["transaction_date"] = snapshot.transaction_date
        if new_snapshot.card_transaction_revision != snapshot.card_transaction_revision:
            prior_values["card_transaction_revision"] = (
                "null" if snapshot.card_transaction_revision is None
                else str(snapshot.card_transaction_revision)
            )
        new_revision = dispute.revision + 1
        dispute.prior_transactions.append(snapshot)
        dispute.revisions.append(
            DisputeRevision(
                revision=new_revision,
                corrected_at=self.config.current_time,
                reason_code_for_change=reason_code_for_change,
                note=note,
                prior_values=prior_values,
                prior_transaction=snapshot,
            )
        )
        dispute.transaction = new_snapshot
        dispute.reason_code = new_reason
        dispute.description = new_description
        dispute.disputed_amount = new_disputed
        dispute.notice_deadline = new_deadline
        dispute.revision = new_revision
        self._event(
            "DISPUTE_CORRECTED",
            dispute.card_reference,
            f"Revision {new_revision}: {reason_code_for_change} — {note}",
            dispute_reference=dispute.dispute_reference,
            transaction_reference=new_snapshot.transaction_reference,
            references={"revision": str(new_revision)},
        )
        payload = self._dispute_payload(dispute)
        return {
            "dispute": {
                "dispute_reference": payload["dispute_reference"],
                "status": payload["status"],
                "revision": payload["revision"],
                "reason_code": payload["reason_code"],
                "description": payload["description"],
                "disputed_amount": payload["disputed_amount"],
                "notice_deadline": payload["notice_deadline"],
                "deadline_state": payload["deadline_state"],
                "transaction": payload["transaction"],
                "revisions": payload["revisions"],
            }
        }

    @tool
    def list_dispute_events(
        self,
        dispute_reference: Optional[str] = None,
        card_reference: Optional[str] = None,
        transaction_reference: Optional[str] = None,
        limit: int = 25,
        offset: int = 0,
    ) -> dict:
        """Read the audit trail of card-protection and dispute activity, newest first.

        At least one of dispute_reference, card_reference or transaction_reference is required so
        the whole desk cannot be dumped in one call.

        Args:
            dispute_reference: Restrict to one dispute's events.
            card_reference: Restrict to one card's events, card-only freeze/unfreeze/block events
                included.
            transaction_reference: Restrict to events tied to one CardBook transaction.
            limit: Maximum events returned, 1-100; defaults to 25.
            offset: Events to skip for pagination; defaults to 0.

        Returns:
            dict: items (event_id, occurred_at, event_type, dispute_reference, card_reference,
            transaction_reference, note, references), total, limit and offset; events are never
            edited or deleted.
        """
        if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= 100:
            return _refusal("invalid_limit", "limit must be an integer from 1 to 100.", "limit")
        if isinstance(offset, bool) or not isinstance(offset, int) or offset < 0:
            return _refusal("invalid_offset", "offset must be an integer of 0 or more.", "offset")
        if dispute_reference is None and card_reference is None and transaction_reference is None:
            return _refusal(
                "filter_required",
                "Supply at least one of dispute_reference, card_reference or transaction_reference.",
                "card_reference",
            )
        for name, value in (
            ("dispute_reference", dispute_reference),
            ("card_reference", card_reference),
            ("transaction_reference", transaction_reference),
        ):
            if value is not None and (not isinstance(value, str) or not value.strip()):
                return _refusal(
                    f"invalid_{name}", f"{name} must be a non-empty string when supplied.", name
                )
        rows = list(self.config.events)
        if dispute_reference is not None:
            rows = [e for e in rows if e.dispute_reference == dispute_reference]
        if card_reference is not None:
            rows = [e for e in rows if e.card_reference == card_reference]
        if transaction_reference is not None:
            rows = [e for e in rows if e.transaction_reference == transaction_reference]
        rows.sort(key=lambda e: e.event_id, reverse=True)
        total = len(rows)
        page = rows[offset : offset + limit]
        return {
            "items": [
                {
                    "event_id": e.event_id,
                    "occurred_at": e.occurred_at,
                    "event_type": e.event_type,
                    "dispute_reference": e.dispute_reference,
                    "card_reference": e.card_reference,
                    "transaction_reference": e.transaction_reference,
                    "note": e.note,
                    "references": dict(e.references),
                }
                for e in page
            ],
            "total": total,
            "limit": limit,
            "offset": offset,
        }


TOOL_CLASS = CardGuard
